"""Export map to Black Ops 3: everything of the loaded Cold War map that can be exported, as ONE drag-and-drop package that also creates the map.

    cw_bo3.py map --name zm_NAME|mp_NAME --cache MAP_KIT_CACHE_FOLDER [--out DIR] [--parts models,world,splines,terrain] [--zip]

What it does, with Cold War running on the map (everything is read from the game, read-only):
    models    every placed model, with all its detail levels, materials and textures               (the `live` command)
    world     the world surfaces, cut into pieces                                                  (the `world` command)
    splines   the spline models, baked and merged into pieces                                      (the `splines` command)
    terrain   the terrain by the TIN method, with its height error in the report                   (the `terrain` command)
then one package:
    bo3/...                                             every part's files, laid out like the game folder
    bo3/map_source/_prefabs/<name>/<name>_cold_war.map  one prefab: every model placement of the map + the world, spline and terrain prefabs at the map origin
    map.json                                            tells install.bat to create the map <name> from the game's own template (zm_ = ZM Mod Level,
                                                        mp_ = MP Mod Level) with that prefab in it, so it shows in the Launcher
    install.bat / READ ME.txt / report/                 the installer asks which Black Ops III folder to use; nothing is written anywhere else
The part of a map that cannot be exported yet is listed in report/map_report.json under not_exportable_yet and at the end of the run.

The placements come from the Map Kit cache of the same map (source/instances.json: model, position, rotation, scale of every placed model).
"""
import json
import os
import re
import shutil
import time
import uuid
from argparse import Namespace
from pathlib import Path

from . import live, package, splines, terrain, world
from . import terrain_floors          # (2026-12-13) terrain under floors
from . import fill
from . import vista
from . import collision
from . import experimental


def _game_pid():
    """the process id of the running Cold War, or None"""
    import subprocess
    try:
        out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq BlackOpsColdWar.exe', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=30).stdout
        row = [x.strip('"') for x in out.strip().splitlines()[0].split('","')] if out.strip().startswith('"') else []
        return int(row[1]) if len(row) > 1 else None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


_PART_PID = {}


def game_on_this_map(cache, say, before):
    """(2026-12-16, mp_hub from cp_ger_hub: Cold War disconnected mid-export and dropped to its main menu, core_frontend; the steps after it read
    THAT map's data: 23 spline records instead of 163, volume decal materials "not listed", 0 of 2 animated models) the map Cold War holds now
    (pipeline.peek_hash: 8 bytes, the id of maps/<kind>/<zone>.d3dbsp) against this export's map (its cache: cw_<id>).
    -> True when it is this map, or when the check cannot be made (no game: each step says that itself). False when Cold War holds ANOTHER
    map or none: CWBO3_NO_GAME is set for the rest of this run (nothing more is read from the game; what needs it is said NOT made) and that
    is said loudly, with how to finish the export."""
    if os.environ.get('CWBO3_NO_GAME'):
        return False
    want = Path(cache).name[3:].lower() if cache is not None and Path(cache).name.startswith('cw_') else None
    if not want or _game_pid() is None:
        return True
    try:
        world._mapkit()
        from mapkit_core import pipeline
        _proc, have = pipeline.peek_hash()
        have = have.lower()
    except (Exception, SystemExit) as e:          # noqa: BLE001 - the reader's own words decide
        if 'no map is loaded' not in str(e):
            say('   (which map Cold War holds could not be checked before %s: %s)' % (before, e))
            return True
        have = None
    if have == want:
        return True
    try:
        label = pipeline.label_for(have) if have else None
        label = None if not label or str(label).startswith('map ') else label          # 'map <id>': no name known
    except Exception:          # noqa: BLE001
        label = None
    os.environ['CWBO3_NO_GAME'] = '1'
    say('\n!! COLD WAR IS NOT ON THIS MAP ANY MORE (checked before %s): it holds %s, not this export\'s map (id %s). A disconnect drops it to '
        'the main menu (core_frontend). NOTHING MORE IS READ FROM THE GAME IN THIS RUN: the steps that need it are said NOT made below. Load the '
        'map in Cold War again and export again: the finished parts are kept and reused.\n'
        % (before, ('%s (id %s)' % (label, have)) if label and have else ('map id %s' % have) if have else 'no map', want))
    return False


def _game_still_running():
    """the same Cold War process as when the part started is still running (a part the game left half-way is never kept)"""
    now = _game_pid()
    return now is not None and _PART_PID.get('pid') == now and not os.environ.get('CWBO3_NO_GAME')

PARTS = ('models', 'world', 'splines', 'terrain')


def quat_to_angles(x, y, z, w):
    """Radiant's pitch yaw roll of a placement quaternion (the conversion of the offline map-source reader, checked there against the game's own map text)"""
    import math
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    r00 = 1 - 2 * (y * y + z * z); r10 = 2 * (x * y + z * w); r20 = 2 * (x * z - y * w); r21 = 2 * (y * z + x * w); r22 = 1 - 2 * (x * x + y * y)
    if math.hypot(r00, r10) < 1e-6:
        # (2026-12-02) pitch exactly +-90 (gimbal lock): yaw and roll are one turn. Before, yaw came out 0 and the turn was lost (Nuketown:
        # p9_zm_ctl_debris_wood_plank_old_128 at 1472 209 -64). Roll 0, yaw from the second column: round trip checked at pitch +90 / -90 /
        # 0 / 45 / -89.999 with random turns, worst matrix error 3e-11.
        r01 = 2 * (x * y - z * w); r11 = 1 - 2 * (x * x + z * z)
        return math.degrees(math.atan2(-r20, math.hypot(r00, r10))), math.degrees(math.atan2(-r01, r11)), 0.0
    return math.degrees(math.atan2(-r20, math.hypot(r00, r10))), math.degrees(math.atan2(r10, r00)), math.degrees(math.atan2(r21, r22))


def num(v):
    s = ('%.4f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def link_tree(src, dst):
    """every file of src into dst (hard link where possible, else a copy); a file that is already there stays -> (files added, files already there)"""
    added = same = 0
    for d, _dirs, fs in os.walk(src):
        rel = os.path.relpath(d, src)
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in fs:
            a, b = os.path.join(d, f), os.path.join(dst, rel, f)
            if os.path.exists(b):
                same += 1
                continue
            try:
                os.link(a, b)
            except OSError:
                shutil.copy2(a, b)
            added += 1
    return added, same


POINTER = 'working_files_are_here.txt'
WORK_NEEDS = 20 * 1024 ** 3          # room a work place must have: a large map's working files are about 10 GB


def work_folder(out, say):
    """Where the export's working files go -> (folder, True when it is not inside the export folder).
    An export that already has working files continues where they are."""
    import hashlib
    import tempfile
    here = out / 'parts'
    ptr = here / POINTER
    if ptr.is_file():
        there = Path(ptr.read_text(encoding='utf8').strip())
        if there.is_dir():
            return there, True
    want = os.environ.get('CWBO3_WORK', '')
    # DEFAULT: Windows' own temp folder, the place every PC has for this (%TEMP%\cwbo3\<id>; the user asked for it, 2026-11-27), with a short
    # name so the deepest working file stays under the 260 characters Windows (without its long-path setting) and Black Ops 3's tools allow.
    # It is removed when the export is complete. Another folder: "Temporary files" on Greyhound's export card (or CWBO3_WORK=<folder>);
    # CWBO3_WORK=off: inside the export folder.
    if want.lower() in ('off', '0', 'no') or (here.is_dir() and any(p.name != POINTER for p in here.iterdir())):
        return here, False
    if not want or want.lower() == 'fast':
        base = Path(tempfile.gettempdir()) / 'cwbo3'
        try:
            base.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(str(base)).free
        except OSError as e:
            say('!! Windows\' temp folder %s cannot be used (%s): the working files stay in the export folder' % (base, e))
            return here, False
        if free < WORK_NEEDS:
            say('!! only %.0f GB free in Windows\' temp folder %s (the export wants about %.0f GB while it runs): the working files stay in the export '
                'folder instead. Choose another "Temporary files" folder on the export card to use a drive with more room.' % (free / 1024 ** 3, base, WORK_NEEDS / 1024 ** 3))
            return here, False
        there = base / hashlib.sha1(str(out).lower().encode()).hexdigest()[:8]
        there.mkdir(parents=True, exist_ok=True)
        here.mkdir(parents=True, exist_ok=True)
        ptr.write_text(str(there), encoding='utf8')
        say('Working files: %s (Windows\' temp folder, the default; "Temporary files" on the export card changes it). They are removed when the '
            'export is complete; the package is written to %s' % (there, out))
        return there, True
    if want.lower() == 'fast':
        want = ''
    base = Path(want) if want else Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()) / 'Greyhound' / 'cw_bo3_work'
    try:
        base.mkdir(parents=True, exist_ok=True)
        if not want and os.path.splitdrive(str(base.resolve()))[0].lower() == os.path.splitdrive(str(out))[0].lower():
            return here, False          # the same disk: nothing to gain
        free = shutil.disk_usage(str(base)).free
    except OSError as e:
        say('!! the fast work folder %s cannot be used (%s): the working files stay in the export folder, which can be much slower' % (base, e))
        return here, False
    if free < WORK_NEEDS:
        say('!! only %.0f GB free at %s (the export wants %.0f GB for its working files): they stay in the export folder, which can be much slower'
            % (free / 1024 ** 3, base, WORK_NEEDS / 1024 ** 3))
        return here, False
    there = base / ('%s_%s' % (out.name, hashlib.sha1(str(out).lower().encode()).hexdigest()[:8]))
    there.mkdir(parents=True, exist_ok=True)
    here.mkdir(parents=True, exist_ok=True)
    ptr.write_text(str(there), encoding='utf8')
    say('Working files: %s (%.0f GB free there). They are removed when the export is complete; the package is written to %s' % (there, free / 1024 ** 3, out))
    return there, True


class Steps:
    """each step of putting the package together, as a step of the tracer (trace.py): a line when it starts and when it ends with its time;
    while it runs, the tracer's NOW lines name the function and the item it is on"""

    def __init__(self, say, every=20.0):
        from . import trace
        self.say, self.what, self.since, self.no, self.trace = say, None, time.time(), 0, trace

    def start(self, what):
        if self.what:
            self.trace.end()
        self.no += 1
        self.what, self.since = what, time.time()
        self.trace.begin('package step %d: %s' % (self.no, what), 'mapexport.run')

    def end(self):
        if self.what:
            self.trace.end()
        self.what = None


def clock(seconds):
    """a duration in words: 45 s, 3 min 20 s, 1 h 12 min"""
    s = int(round(seconds))
    if s < 90:
        return '%d s' % s
    if s < 3600:
        return '%d min %02d s' % (s // 60, s % 60)
    return '%d h %02d min' % (s // 3600, s % 3600 // 60)


def load_exclude(cache, include_hidden=False):
    """what the user hid in the Map Kit viewer (<cache>/viewer/export_exclude.json): (model names, {(name, x, y, z rounded)}). Empty when
    there is no such file or everything is to be exported."""
    f = Path(cache) / 'viewer' / 'export_exclude.json'
    if include_hidden or not f.is_file():
        return set(), set()
    try:
        d = json.loads(f.read_text(encoding='utf8'))
    except ValueError:
        return set(), set()
    return set(d.get('models') or []), {(p[0], round(float(p[1])), round(float(p[2])), round(float(p[3]))) for p in d.get('placements') or [] if len(p) >= 4}


SPAWNED = 'cw_spawned'          # the targetname of everything the game itself spawns
SCRIPT_MODEL_BUDGET = 600          # above this many script models the export says so loudly (BO3 has a limit on entities)


def named_models(cache):
    """{(x, y, z rounded): targetname} of the placements Cold War names for its scripts (Map Kit: source/model_names.json)"""
    f = Path(cache) / 'source' / 'model_names.json'
    out = {}
    try:
        for m in json.loads(f.read_text(encoding='utf8')).get('models') or []:
            o = m.get('origin') or []
            if m.get('targetname') and len(o) == 3:
                out[(round(o[0]), round(o[1]), round(o[2]))] = str(m['targetname'])
    except (OSError, ValueError):
        pass
    # (2026-12-06, zm_mauer) the live name table is not found on every map (Mauer: model_names.json empty, so its 134 named script models,
    # 43 of them what the zombie doors open, were hidden as models the game spawns). The offline entities name them too: their script_model
    # rows with a targetname and a real model (not a brush model or a hashed name) are added where the live table has nothing at that spot.
    f2 = Path(cache) / 'source' / 'entities_offline.json'
    try:
        for e in json.loads(f2.read_text(encoding='utf8')).get('entities') or []:
            k, o = e.get('keys') or {}, e.get('origin') or []
            tn, mdl = k.get('targetname'), str(k.get('model') or '')
            if k.get('classname') == 'script_model' and tn and len(o) == 3 and mdl and mdl[0] not in '#*':
                out.setdefault((round(o[0]), round(o[1]), round(o[2])), str(tn))
    except (OSError, ValueError):
        pass
    return out


def name_at(named, x, y, z):
    k = (round(x), round(y), round(z))
    for dx in (0, -1, 1):
        for dy in (0, -1, 1):
            for dz in (0, -1, 1):
                n = named.get((k[0] + dx, k[1] + dy, k[2] + dz))
                if n:
                    return n
    return None


def fx_lightdefs(final, name):
    """the light definitions (cookies) of the map's effect lights: <map>_cw_fx_cookies.gdt, light.gdf entries"""
    out = []
    for g in sorted((Path(final) / 'bo3' / 'source_data').rglob('%s_cw_fx_cookies.gdt' % name)):
        out += re.findall(r'^\t"([^"]+)" \( "light\.gdf" \)', g.read_text(encoding='utf8', errors='replace'), re.M)
    return sorted(set(out))


def script_fx_script(name, kind, effects, lightdefs=()):
    """the effects only the map's scripts start in Cold War -> a client script that registers each one (level._effect) and plays none, so they
    are in the map, ready for a script of yours, and nothing shows them -> (path under usermaps/<name>, #using line, zone lines, text)"""
    ns = name + '_cw_script_fx'
    t = ['// Made by the Greyhound plugin "Cold War to BO3 materials" for the map %s. It is made again by every install of the package.' % name,
         '// The %d effects Cold War loads with this map that nothing in the map places: its scripts start them. They are registered here and' % len(effects),
         '// NOT played (nothing shows them). To play one from your own client script:   playfx( localclientnum, level._effect[ "fx_<hash>" ], origin );', '',
         '#using scripts\\codescripts\\struct;', '', '#namespace %s;' % ns, '', 'function autoexec __init__()', '{']
    t += [chr(9) + 'level._effect[ "%s" ] = "%s";' % (e, e) for e in effects]
    t += ['}', '']
    rel = 'scripts/%s/%s.csc' % (kind, ns)
    crlf = chr(13) + chr(10)
    # (2026-12-07, mp_icbm link: 'Cookie "cwfx_t9_gobo_spotlight_07_ribbed_diffuser" ignored for light, try adding this asset earlier in the zone
    # file') an effect light's cookie must be in the zone BEFORE the effect - and before the script that registers the effects, which loads them
    # (the second ICBM link: lightdef after that scriptparsetree line was still too late): lightdef lines first; install.ps1 puts them at the top
    zone = crlf.join(['lightdef,%s' % d for d in lightdefs] + ['scriptparsetree,%s' % rel] + ['fx,%s' % e for e in effects])
    return rel, '#using %s;' % rel.rsplit('.', 1)[0].replace('/', chr(92)), zone, crlf.join(t)


def groups_script(name, kind, groups):
    """the generated script: hides at the start what the game spawns, and gives one call to show / hide any group
    -> (path under usermaps/<name>, the #using line, the zone line, text)"""
    ns = name + '_cw_groups'
    hidden = [g for g, v in sorted(groups.items()) if v['hidden']]
    shown = [g for g, v in sorted(groups.items()) if not v['hidden']]
    t = ['// Made by the Greyhound plugin "Cold War to BO3 materials" for the map %s. It is made again by every install of the package:' % name,
         '// put your own changes in your own script and call  %s::show_group( "name" )  /  %s::hide_group( "name" )  from there.' % (ns, ns), '//',
         '// Groups of script models in this map (layer names in Radiant say the same):']
    t += ['//   %-44s %5d models   %s' % (g, v['count'], 'HIDDEN at the start (the game spawns these itself)' if v['hidden'] else 'shown at the start') for g, v in sorted(groups.items())]
    t += ['', '#using scripts\\codescripts\\struct;', '#using scripts\\shared\\system_shared;', '', '#namespace %s;' % ns, '',
          'function autoexec __init__sytem__()', '{', '\tsystem::register( "%s", &__init__, &__main__, undefined );' % ns, '}', '',
          'function __init__()', '{', '}', '', 'function __main__()', '{', '\tlevel thread hide_at_start();', '}', '',
          'function hide_at_start()', '{', '\twait 0.05;']
    t += ['\thide_group( "%s" );' % g for g in hidden]
    t += ['\t// hide_group( "%s" );          // %d models, shown at the start: take the // away to hide them' % (g, groups[g]['count']) for g in shown]
    t += ['}', '', '// Hides every script model of a group (by its targetname).', 'function hide_group( str_name )', '{',
          '\ta_ents = GetEntArray( str_name, "targetname" );', '\tforeach ( ent in a_ents )', '\t{', '\t\tent Hide();', '\t\tent NotSolid();', '\t}', '}', '',
          '// Shows every script model of a group again.', 'function show_group( str_name )', '{',
          '\ta_ents = GetEntArray( str_name, "targetname" );', '\tforeach ( ent in a_ents )', '\t{', '\t\tent Show();', '\t\tent Solid();', '\t}', '}', '',
          '// Of what the game spawns, shows only the models of one kind (script_noteworthy = the model\'s name).', 'function show_spawned_model( str_model )', '{',
          '\ta_ents = GetEntArray( "%s", "targetname" );' % SPAWNED, '\tforeach ( ent in a_ents )', '\t{',
          '\t\tif ( isdefined( ent.script_noteworthy ) && ent.script_noteworthy == str_model )', '\t\t{', '\t\t\tent Show();', '\t\t\tent Solid();', '\t\t}', '\t}', '}', '']
    return 'scripts/%s/%s.gsc' % (kind, ns), '#using scripts\\%s\\%s;' % (kind, ns), 'scriptparsetree,scripts/%s/%s.gsc' % (kind, ns), '\r\n'.join(t)


def baked_prefab_names(names, gh=None, say=print):
    """placed names that are baked prefabs -> {short name: [*<name>.map_<id>_16 ...]} (cold-war-mapkit/mapkit_core/prefabnames.py: the game's
    model list when it runs, else the offline names database). They are ASKED for by the full name; both routes WRITE them under the short
    name the placements use. {} when the Map Kit is not beside this plug-in."""
    try:
        world._mapkit()
        from mapkit_core import prefabnames
    except Exception as e:          # noqa: BLE001
        say('!! baked prefab models could not be looked up (%s): placements of prefabs may come out missing' % e)
        return {}
    listed = []
    if gh is not None:
        try:
            code, out, _ = gh.run(['assets', 'list', '--type', 'model', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=900)
            listed = [a.get('name') for a in gh.json_result(out).get('assets', []) if '.map_' in (a.get('name') or '')]
        except Exception:          # noqa: BLE001 - the names database still resolves them
            listed = []
    return prefabnames.resolve(names, listed)


def _tree_stats(folder):
    n = size = 0
    for d, _, fs in os.walk(folder):
        for f in fs:
            n += 1
            try:
                size += os.path.getsize(os.path.join(d, f))
            except OSError:
                pass
    return n, size


def terrain_fallback(pd, sn):
    """(2026-11-29) why the terrain got plain materials instead of its own shader when that was NOT asked for (CWBO3_TERRAIN_PLAIN), else None.
    Nuketown: a Greyhound settings bug made the capture fail, the plain fallback was counted as 'terrain ok' and the working files were removed."""
    f = Path(pd) / sn / 'terrain_report.json'
    try:
        why = json.loads(f.read_text(encoding='utf8')).get('terrain_material_why_plain') if f.is_file() else None
    except ValueError:
        return None
    return None if not why or 'CWBO3_TERRAIN_PLAIN' in str(why) else str(why)


def part_complete(pd, pkg, fallback=None):
    """(2026-11-29) written as a part's last act: its package's file count and bytes. A resume reuses the part only when this matches the disk.
    fallback: the part was made, but not the way it should be (plain terrain): a resume makes it again"""
    n, size = _tree_stats(pkg)
    rec = dict(package=Path(pkg).name, files=n, bytes=size, at=time.strftime('%Y-%m-%d %H:%M:%S'))
    if fallback:
        rec['fallback'] = fallback
    (Path(pd) / 'part_complete.json').write_text(json.dumps(rec, indent=1), encoding='utf8')


def part_check(pd, pkg):
    """-> (True | False | None for 'no record', how it was judged). False: the part must be made again"""
    rec = Path(pd) / 'part_complete.json'
    n, size = _tree_stats(pkg)
    if not rec.is_file():
        return None, '%s files, %.0f MB on disk, no record to compare with' % (format(n, ','), size / 2 ** 20)
    try:
        r = json.loads(rec.read_text(encoding='utf8'))
    except ValueError:
        return False, 'its "complete" record cannot be read'
    if r.get('fallback'):
        return False, 'it was made with a stand-in (%s)' % str(r['fallback'])[:200]
    if r.get('files') != n or r.get('bytes') != size:
        return False, 'its files changed since it finished (recorded %s files / %.0f MB, now %s / %.0f MB)' % (
            format(r.get('files') or 0, ','), (r.get('bytes') or 0) / 2 ** 20, format(n, ','), size / 2 ** 20)
    return True, '%s files, %.0f MB, as recorded %s' % (format(n, ','), size / 2 ** 20, r.get('at', ''))


def play_area_plan(cache, mode, other=None):
    """the play-area plan of the map's static placements (playarea.py), or None when the cache has no placement list.
    other: {source: count} of the other static models the export writes (other_static_models): they count against the same limit"""
    from . import playarea
    inst = Path(cache) / 'source' / 'instances.json'
    if not inst.is_file():
        return None
    d = instances(cache)          # (2026-12-08) with the clutter rows: they count against the static model limit like every static model
    rect, src = minimap_play_rect(cache)
    return playarea.plan(d['names'], d['rows'].get('static') or [], mode or 'auto', rect=rect, rect_source=src, other=other)


def other_static_models(work, name, parts=('world', 'splines', 'terrain')):
    """(2026-12-12, the user: "do the spline count fix too why isnt it included for maps") the static models the export writes BESIDES the
    placements: every misc_model in the prefabs of the world / splines / terrain parts (mp_drive: 244 spline models) -> {part: count}.
    Black Ops 3 counts them under the same 65,536 as the placements; the Auto play area left them to its 1,024 headroom."""
    out = {}
    for part in parts:
        root = Path(work) / part / ('%s_%s_bo3_package' % (name, part)) / 'bo3' / 'map_source'
        n = 0
        for f in (root.rglob('*.map') if root.is_dir() else []):
            try:
                n += f.read_bytes().count(b'"classname" "misc_model"')
            except OSError:
                continue
        if n:
            out[part] = n
    return out


def minimap_play_rect(cache):
    """(2026-12-07, mp_sm_gas_station) a multiplayer map's playable area is its MINIMAP: the two minimap_corner entities. The middle of the static
    placements (the rule for every other map) took Gas Station's vista in: 10,500 x 11,400 units against a minimap of 8,400 x 4,700, so its terrain
    had to collide over four times the reachable area and came out at 16 units. Grown to hold every spawn point (none was outside). -> (rect, 'minimap')
    or (None, None) when the map has no two corners or they make no sensible area"""
    from . import minimap
    cs = minimap.corners(cache)
    if len(cs) != 2:
        return None, None
    x0, x1 = sorted((cs[0][0], cs[1][0]))
    y0, y1 = sorted((cs[0][1], cs[1][1]))
    if not (1024 <= x1 - x0 <= 60000 and 1024 <= y1 - y0 <= 60000):
        return None, None
    d = Path(cache) / 'source' / 'entities' / 'entitylist'
    for f in sorted(d.glob('class_*spawn*.json')) if d.is_dir() else []:
        try:
            for x, y in re.findall(r'"origin":\s*\[\s*(-?[\d.e+-]+),\s*(-?[\d.e+-]+),', f.read_text(encoding='utf8')):
                x0, x1, y0, y1 = min(x0, float(x)), max(x1, float(x)), min(y0, float(y)), max(y1, float(y))
        except (OSError, ValueError):
            continue
    return [x0, y0, x1, y1], 'minimap'


KINDS = ('static', 'entity', 'dynamic', 'vehicle', 'attached')          # attached: parts the game spawns on dynamic / entity props (attachments.py, 2026-12-02)


def instances(cache):
    """the Map Kit's placements (source/instances.json) with the vehicles the export built (vehicles.py) as a fourth kind, 'vehicle'.
    (2026-12-01) attached models the game lists at their parent's transform (children on a bone: M35 truck wheels) are moved onto their
    bones (attachments.py, tables in source/attachment_tables.json); rows are only moved, never dropped; parts the game spawns on dynamic / entity
    props are ADDED as kind "attached" (2026-12-02). The ledger: d['attach']."""
    from . import vehicles, attachments
    d = json.loads((Path(cache) / 'source' / 'instances.json').read_text(encoding='utf8'))
    d['attach'] = attachments.apply(cache, d['names'], d['rows'])
    d['rows']['vehicle'] = vehicles.rows(cache, d['names'])
    # (2026-12-08) the props Cold War draws through its clutter system (clutter.py, read from the game files by clutter.build): static rows at
    # the END of the static list (existing indexes and guids stay), not where a placement of the same model already stands
    # (2026-12-09, the user: "clutter should be an optional export ... why is it default on? clutter takes so many model space") the map export
    # sets CWBO3_CLUTTER from the Extras chip "Clutter" (off by default); the patch step "clutter" (asked by name) leaves it unset = on
    if os.environ.get('CWBO3_CLUTTER', '1') != '0':
        from . import clutter
        add, led = clutter.rows(cache, d['names'], [r for k in KINDS for r in d['rows'].get(k) or []])
    else:
        add, led = [], dict(instances=0, already_placed=0, added=0, models_added=0, procedural=[], off=True)
    d['clutter'] = dict(led, start=len(d['rows'].get('static') or []))
    d['rows'].setdefault('static', []).extend(add)
    return d


def case_aliases(used_names, bo3_models):
    """{placed name: the model already made for the same name in another letter case} (Black Ops 3 asset names are not case sensitive)"""
    by_lower = {k.lower(): v for k, v in bo3_models.items()}
    return {n: by_lower[n.lower()] for n in used_names if n not in bo3_models and n.lower() in by_lower}


def cold_war_prefab(path, name, cache, bo3_models, part_prefabs, hidden=(frozenset(), frozenset()), hidden_count=None, groups=None, play_cut=frozenset(), play_count=None):
    """the one prefab of the map: a misc_model per placement whose model was exported, and a misc_prefab per part -> (placements written, left out {model: count}).
    play_cut: static row indexes left out to fit Black Ops 3's static model limit (play_area_plan), counted in play_count."""
    lines = ['iwmap 4', '"000_Global" flags  active', '"000_Global/%s models" flags  expanded' % name, '"000_Global/%s world" flags  expanded' % name,
             '// entity 0', '{', '"classname" "worldspawn"', '}']
    n, left, written = 1, {}, 0
    named = named_models(cache)
    layers = set()
    # (2026-12-06) the hidden 'spawned by the game' script models go to a prefab of their own that the map does NOT place: Black Ops 3 has
    # 1,024 game entities, and on zm_nuke_b 703 of these (+ the template's and the game's own) stopped the map ("G_Spawn: no free entities"),
    # as on mp_miami 12-03. Their script group stays; add <map>_cw_spawned.map in Radiant to bring any of them back.
    spawned, spawned_layers = [], set()
    inst = Path(cache) / 'source' / 'instances.json'
    if inst.is_file():          # counted even when no model at all was exported: a map without its models must say so
        d = instances(cache)
        names = d['names']
        clutter_from = (d.get('clutter') or {}).get('start')
        for kind in KINDS:
            for k, r in enumerate(d['rows'].get(kind) or []):
                nm = names[int(r[0])]
                if kind == 'static' and k in play_cut:          # outside the play area, left out to fit the static model limit: listed, never silent
                    if play_count is not None:
                        play_count[nm] = play_count.get(nm, 0) + 1
                    continue
                if nm in hidden[0] or (nm, round(float(r[1])), round(float(r[2])), round(float(r[3]))) in hidden[1]:
                    if hidden_count is not None:          # hidden in the viewer: left out on purpose, counted apart from what is missing
                        hidden_count[nm] = hidden_count.get(nm, 0) + 1
                    continue
                model = bo3_models.get(names[int(r[0])])
                if not model:
                    left[names[int(r[0])]] = left.get(names[int(r[0])], 0) + 1
                    continue
                p, y, ro = quat_to_angles(r[4], r[5], r[6], r[7])
                guid = str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/%s/%d' % (name, kind, k))).upper()
                tn = name_at(named, r[1], r[2], r[3]) if named else None
                ek = r[9] if kind == 'attached' and len(r) > 9 else kind          # an added part goes with its parent: hidden with a spawned entity, a model with a dynamic prop
                group = tn or (SPAWNED if ek == 'entity' else None)          # a model a script must reach: a script model with a name
                if group is not None and groups is not None:
                    g = groups.setdefault(group, dict(count=0, hidden=tn is None, models={}))
                    g['count'] += 1
                    g['models'][nm] = g['models'].get(nm, 0) + 1
                    layer = '000_Global/%s %s' % (name, 'spawned by the game (hidden at the start)' if tn is None else 'models ' + tn)
                    ent = ['// entity %d' % (spawned.count('{') + 1 if tn is None else n), '{', 'guid "{%s}"' % guid, 'layer "%s"' % layer, '"classname" "script_model"', '"angles" "%s %s %s"' % (num(p), num(y), num(ro)),
                              '"model" "%s"' % model, '"origin" "%s %s %s"' % (num(r[1]), num(r[2]), num(r[3]))] + (['"modelscale" "%s"' % num(r[8])] if abs(r[8] - 1.0) > 1e-4 else []) + [
                              '"targetname" "%s"' % group] + (['"script_noteworthy" "%s"' % nm] if tn is None else []) + ['"cw_kind" "%s"' % ('spawned by the game' if tn is None else 'named for scripts'), '}']
                    if tn is None:          # hidden, spawned by the game: its own prefab, not placed (see above)
                        spawned_layers.add(layer)
                        spawned += ent
                    else:          # named script models: moved to a prefab of their own at the end (split_script_models), after every step edited them
                        layers.add(layer)
                        lines += ent
                        n += 1
                    written += 1
                    continue
                lay = '000_Global/%s %s' % (name, 'vehicles' if kind == 'vehicle' else 'models')          # vehicles: built from the game's assemblies (vehicles.py)
                if kind == 'vehicle':
                    layers.add(lay)
                elif kind == 'static' and clutter_from is not None and k >= clutter_from:          # (2026-12-08) Cold War's clutter (clutter.py)
                    from . import clutter
                    lay = clutter.layer(name, nm)
                    layers.add(lay)
                lines += ['// entity %d' % n, '{', 'guid "{%s}"' % guid, 'layer "%s"' % lay, '"classname" "misc_model"', '"angles" "%s %s %s"' % (num(p), num(y), num(ro)),
                          '"model" "%s"' % model, '"origin" "%s %s %s"' % (num(r[1]), num(r[2]), num(r[3]))] + (['"modelscale" "%s"' % num(r[8])] if abs(r[8] - 1.0) > 1e-4 else []) + ['"static" "1"', '}']
                n += 1
                written += 1
    for pf in part_prefabs:
        guid = str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/prefab/' + pf)).upper()
        lines += ['// entity %d' % n, '{', 'guid "{%s}"' % guid, 'layer "000_Global/%s world"' % name, '"classname" "misc_prefab"', '"angles" "0 0 0"', '"model" "%s"' % pf, '"origin" "0 0 0"', '}']
        n += 1
    if layers:          # the layers of the groups are declared with the others, at the top
        at = lines.index('// entity 0')
        lines[at:at] = ['"%s" flags  expanded' % x for x in sorted(layers)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(lines) + '\n', encoding='utf8', newline='\n')
    if spawned:          # NOT placed by the map prefab (layout.py files it under preview/)
        sp = path.with_name(path.name.replace('_cold_war.map', '_cw_spawned.map'))
        sp.write_text('\n'.join(['iwmap 4', '"000_Global" flags  active'] + ['"%s" flags  expanded' % x for x in sorted(spawned_layers)] +
                                ['// entity 0', '{', '"classname" "worldspawn"', '}'] + spawned) + '\n', encoding='utf8', newline='\n')
    return written, left


README = """{name}  -  a Cold War map for Black Ops 3 (mod tools)

Made {date} by the Greyhound plugin "Cold War to BO3 materials" from the map loaded in the game.
In this package: {inside}.

INSTALL  (close Radiant, the Launcher and the game first)

  Double-click  install.bat
      It shows the Black Ops III folders it found and asks which one to use (or lets you browse to another). Nothing is written anywhere you
      did not pick. It keeps a copy of any file it would replace (here, under backup_...), copies the files, updates the asset database and
      CREATES THE MAP  {name}  from the "{template}" map template{template_note}, with the Cold War content added as one prefab:
          map_source\\{kind}\\{name}.map        open this in Radiant
          usermaps\\{name}\\                    scripts and zone files, so the map shows in the Launcher
      If a map of that name is already there it is not replaced: only the prefab is added to it when it is missing.
  By hand instead: drag everything inside the folder  bo3  onto your Black Ops III folder, make a new {kind} map in the Launcher, and in Radiant
      add the prefab  _prefabs/{name}/{name}_cold_war.map  to it.

WHAT YOU GET
  {placements} model placements at their Cold War positions, and at the map origin: {prefabs}.
  The template's own starter room and spawns are still in the map: move or delete them in Radiant as you like. Nothing is compiled for you.

NOT EXPORTABLE YET  (also in report\\map_report.json)
{not_yet}
BUILD AND PLAY  (after install.bat)
  1. Start the Black Ops III Mod Tools Launcher and pick the map {name} in its list.
  2. Tick Compile, Light and Link (and Run to play it straight away), then press Build. The first build of a big map can take an hour or more.
  3. To change the map, open it in Radiant from the Launcher.

IF SOMETHING GOES WRONG
  Send the author {name}_export_log.txt (in the export folder, beside this package), this READ ME and a screenshot of the error.

SEND THIS MAP TO SOMEONE
  This package has everything the map needs (the export checked it: "STANDALONE: yes" near the end of the export log).
  - Not installed on your PC yet: send this whole folder (or a zip of it). The other person double-clicks install.bat.
  - Already installed on your PC: make a clean copy first, without your PC's install records, backups and work folders:
        Greyhound plug-in command  handoff  (cw_bo3.py handoff "<this folder>" --zip)
    and send that copy. They need Black Ops III with its Mod Tools; Python is only needed for the optional extras (fix_materials.bat,
    inject_collision.bat).

REMOVE  (close Radiant, the Launcher and the game first)
  1. Double-click  uninstall.bat  (or use Uninstall on the Greyhound export card).
  2. It lists everything it would take out of your Black Ops III folder and asks before it changes anything.
  3. It removes the files this package added and puts back any file it had replaced. The map {name} it created
     (map_source\\{kind}\\{name}.map and usermaps\\{name}) is MOVED into a removed_... folder inside this package, not deleted:
     run install.bat again to put everything back.
  4. Afterwards you can delete this package folder. Copy out anything you want to keep first (the removed_... folder holds the map with
     any work you did on it in Radiant).

These are assets of Call of Duty: Black Ops Cold War, for use with the Black Ops III Mod Tools by people who own both games.
"""


def run(o, convert, say=print):
    from . import trace
    globals()['trace'] = trace
    trace.use(say, every=15.0)          # NOW lines every 15 s: the running step, its function, the item it is on
    os.environ['CWBO3_PACKAGE_MOVE'] = '1'          # the parts' set folders are temporary stages: moved into their packages, not linked file by file
    # (2026-12-09, the user: "have a advanced selection option ... without being a obstacle ... keeping the current layout") the card's ADVANCED
    # OPTIONS ride in the same list as the Extras chips (Greyhound's settings store keeps only the settings it knows, so no new setting):
    #   ents=triggers+volumes+...  -> CWBO3_ENTITY_TYPES (entity groups to write; absent = all)      lift=off -> CWBO3_TERRAIN_LIFT
    #   liftfade=1024+2048 -> CWBO3_TERRAIN_LIFT_FADE      liftcap=2 -> CWBO3_TERRAIN_LIFT_CAP      cwbo3_x=v / cw_x=v -> that switch
    # Each one is said in the log; anything that is not a switch name with a plain value is ignored and said.
    for tok in [x.strip() for x in str(getattr(o, 'experimental', '') or '').replace(';', ',').split(',') if '=' in x]:
        k, v = [s.strip() for s in tok.split('=', 1)]
        if k.lower() == 'parts':          # the card's Parts row arrives as --parts (the Map Kit's export window passes it)
            continue
        ku = {'ENTS': 'CWBO3_ENTITY_TYPES', 'LIFT': 'CWBO3_TERRAIN_LIFT', 'LIFTFADE': 'CWBO3_TERRAIN_LIFT_FADE',
              'LIFTCAP': 'CWBO3_TERRAIN_LIFT_CAP'}.get(k.upper(), k.upper())
        v = v.replace('+', ',') if ku == 'CWBO3_ENTITY_TYPES' else v.replace('+', ' ') if ku == 'CWBO3_TERRAIN_LIFT_FADE' else v
        if not re.fullmatch(r'(CWBO3|CW)_[A-Z0-9_]{1,60}', ku) or not re.fullmatch(r'[A-Za-z0-9_.,\- ]{0,200}', v):
            say('!! advanced option IGNORED (not a CWBO3_ / CW_ switch with a plain value): %s' % tok)
            continue
        os.environ[ku] = v
        say('advanced option: %s=%s' % (ku, v))
    # (2026-12-09) clutter only when asked for: the Extras chip "Clutter" (--experimental ...,clutter), or CWBO3_CLUTTER=1 set by hand
    want_clutter = 'clutter' in [x.strip().lower() for x in str(getattr(o, 'experimental', '') or '').replace(';', ',').split(',')] \
        or os.environ.get('CWBO3_CLUTTER') == '1'
    os.environ['CWBO3_CLUTTER'] = '1' if want_clutter else '0'          # instances() reads it: every placement list of this run agrees
    name = (o.name or '').lower()
    if not re.fullmatch(r'(zm|mp)_[a-z0-9_]{1,24}', name):
        say('the map needs a name that starts with zm_ or mp_ (letters, digits, _): for example zm_ubahn or mp_ubahn')
        return 2
    kind = name[:2]
    cache = Path(o.cache) if o.cache else None
    if cache is None or not (cache / 'source' / 'instances.json').is_file():
        say('the Map Kit cache of this map is needed for the model placements (--cache <folder>, the one with source/instances.json): prepare the map in the Map Kit first')
        return 2
    fx_gallery_only = bool(getattr(o, 'fx_gallery_only', False))          # only the effects, each once in rows: to look at and debug them
    gallery_only = fx_gallery_only or bool(getattr(o, 'gallery_only', False))          # only the models and a map that shows each of them once, in rows
    with_gallery = not fx_gallery_only and (gallery_only or bool(getattr(o, 'gallery', False)))
    parts = [] if fx_gallery_only else ['models'] if gallery_only else [p for p in (o.parts or ','.join(PARTS)).split(',') if p in PARTS]
    out = Path(o.out).resolve() if o.out else Path.cwd() / name
    (out / 'parts').mkdir(parents=True, exist_ok=True)
    work, work_away = work_folder(out, say)
    # (2026-12-03) the map's prepared zone, when this PC has one: the model step reads the LOD switch distances there for every model Greyhound
    # wrote no <model>.lods.json for (models.zone_lods; no game needed). Without it those models are said as having none.
    from . import vehicles as _vehicles
    _zone, _zwhy = _vehicles.zone_for(cache)
    if _zone:
        os.environ['CWBO3_LOD_ZONE'] = _zone
    else:
        os.environ.pop('CWBO3_LOD_ZONE', None)
        say('LOD switch distances: only from Greyhound\'s lods.json files (%s)' % _zwhy)
    # This PC, measured once (machine.py: only the work folder's disk speed, cores, free memory, free space): how many models Greyhound
    # writes at once and how many pictures / models are converted at once. A setting the user made (CWBO3_IMAGE_JOBS, CWBO3_MODEL_JOBS) wins.
    from . import machine
    pc = machine.profile(out, work)
    pc_set = machine.choose(pc)
    pc_line, pc_warn = machine.summary(pc, pc_set)
    say(pc_line)
    for w in pc_warn:
        say(w)
    os.environ.setdefault('CWBO3_IMAGE_JOBS', 'auto')          # (2026-12-10) measured again before each batch of pictures (convert.py)
    os.environ.setdefault('CWBO3_MODEL_JOBS', str(pc_set['picture_workers']))
    model_writers = pc_set['model_writers']
    exe = live.find_greyhound(getattr(o, 'greyhound', None))
    # the name list the Map Kit resolves model names with: its choice (echo000 when installed, else Greyhound's bundled tables; 2026-12-10)
    name_db = os.environ.get('CW_NAME_DB') or 'bundled'
    try:
        common, _gh = world._mapkit()
        name_db = _gh.NAME_DB          # the name list the Map Kit cache's model names were resolved with
        if exe is None and common.GREYHOUND.exists():
            exe = common.GREYHOUND
    except world.WorldError:
        pass
    # (2026-12-09, the user: "what if someone is missing" the name database) the export turns hashes into names with Greyhound's BUNDLED name
    # tables (package_index\*.wni beside Greyhound.exe, shipped in the release). The optional Settings > Name database (cod-name-db) is not used
    # by the export. Without the bundled tables every model / material / picture would get a hash name: stop before any work, and say why.
    if exe is not None:
        pidx = Path(exe).parent / 'package_index'
        miss = [n for n in ('fnv1a_xmodels.wni', 'fnv1a_xmaterials.wni', 'fnv1a_ximages.wni') if not (pidx / n).is_file()]
        if miss:
            say('!! NAME TABLES MISSING: %s not found in %s. Without them models, materials and pictures get hash names (xmodel_..., '
                'xmaterial_...) and the export cannot match them. Extract the WHOLE Greyhound release again (keep the package_index folder beside '
                'Greyhound.exe), then export again. Nothing was exported.' % (', '.join(miss), pidx))
            return 2
        say('name tables: Greyhound\'s bundled ones, %d files in %s' % (len(list(pidx.glob('*.wni'))), pidx))
    done, not_yet, prefabs, bo3_models, live_why, failed_parts = {}, [], [], {}, {}, []
    none_on_map = set()          # parts this map does not have (no terrain grid): nothing is missing, so not "NOT made" and not exit 2
    hidden = load_exclude(cache, bool(getattr(o, 'include_hidden', False)))          # what the user hid in the viewer is left out, and said
    hidden_count = {}
    if hidden[0] or hidden[1]:
        say('%d models and %d single placements are hidden in the Map Kit viewer: they are LEFT OUT of this export (--include-hidden exports them too)' % (len(hidden[0]), len(hidden[1])))
    fill_paths = [Path(p) for p in (getattr(o, 'fill_from', None) or [])]
    if terrain.local('offline_sets') is not None:
        fill_paths.append(terrain.local('offline_sets'))
    # (2026-11-30) vehicles: built from the game's own assemblies in the map's zone (offline, vehicles.py) BEFORE the parts, so the models part
    # exports their models from the running game with every other model; then placed as the fourth kind of placement ('vehicle')
    if not gallery_only and not want_clutter:
        say('clutter: OFF (Extras chip "Clutter"): the small props Cold War scatters as clutter (oil cans, hub caps, grass, cacti) are not '
            'exported; they take a lot of Black Ops 3\'s static model space')
    if not gallery_only and want_clutter:
        from . import clutter
        _cdoc, cline = clutter.build(cache, say)          # (2026-12-08) Cold War's placed clutter, from the game files (clutter.py)
        say(cline)
        if cline.startswith('!!'):
            not_yet.insert(0, dict(what='THE PROPS COLD WAR DRAWS AS CLUTTER', why=cline[3:]))
        else:
            cled = instances(cache)['clutter']
            say('clutter: %d placed by this export (%d new models), %d already in the placement list' % (cled['added'], cled['models_added'], cled['already_placed']))
            if cled.get('procedural'):
                not_yet.append(dict(what='%d procedural ground cover rules (%s)' % (len(cled['procedural']), ', '.join(x['model'] for x in cled['procedural'][:6])),
                                    why='Cold War keeps only a count per grid cell and places them on the GPU; their terrain layer is not stored: not placed by guess (clutter.py)'))
        from . import vehicles
        _vdoc, vline = vehicles.build(cache, None, say)
        say(vline)
        if vline.startswith('!!'):
            not_yet.insert(0, dict(what='THE VEHICLES OF THE MAP', why=vline[3:]))
        # (2026-12-01) attachment tables of the placed models (offline, attachments.py): children on bones are moved onto them, said loudly
        from . import attachments
        _adoc, aline = attachments.build(cache, None, say)
        say(aline)
        if aline.startswith('!!'):
            not_yet.insert(0, dict(what='ATTACHED MODELS (wheels etc. on bones)', why=aline[3:]))
        else:
            for line in attachments.summary(instances(cache)['attach']):
                say(line)
                if line.startswith('!!'):
                    not_yet.append(dict(what='ATTACHED MODELS', why=line[3:]))
    t0 = time.time()
    part_secs = {}          # how long each part took in this run; None = it was already made by an earlier run
    no_terrain = out / 'parts' / 'this_map_has_no_terrain_grid.txt'          # written when the game said so: a later run does not ask again
    for part in parts:
        t_part = time.time()
        if part == 'terrain' and no_terrain.is_file():
            not_yet.append(dict(what='terrain', why='this Cold War map has no terrain height grid: its ground is part of the world surfaces, so there is no terrain part to make'))
            say('\n[%s]  part %d of %d: TERRAIN  -  this map has no terrain height grid (found by an earlier run): nothing to make' % (time.strftime('%H:%M:%S'), parts.index(part) + 1, len(parts)))
            none_on_map.add(part)
            continue
        pd, sn = work / part, name + '_' + part
        pkg = pd / (sn + '_bo3_package')
        say('== %s' % part)
        heard = []          # what this part says while it runs: its own reason is kept when it makes nothing
        _say = say

        def say(text, _keep=heard, _out=_say):
            _keep.append(str(text))
            _out(text)
        was_made = pkg.is_dir() and not o.force
        if was_made:          # (2026-11-29) a part is reused only when its "complete" record matches what is on disk (part_complete / part_check)
            ok, why = part_check(pd, pkg)
            if ok is None:
                say('   !! %s: made by an earlier version that wrote no "complete" record: reused as it is (%s), the record is written now' % (part, why))
                part_complete(pd, pkg)
            elif not ok:
                say('   !! %s: NOT reused - %s. It is made again (the old one is kept as %s)' % (part, why, pkg.name + '.incomplete'))
                bad = pkg.with_name(pkg.name + '.incomplete')
                if bad.exists():
                    shutil.rmtree(bad, ignore_errors=True)
                pkg.rename(bad)
                was_made = False
            else:
                say('   %s: complete (%s) - reused' % (part, why))
        # (2026-12-17, the user: "the user never asked for it to be cache") every part is read fresh: never built from an earlier export's read
        _PART_PID['pid'] = _game_pid()
        if not was_made:
            game_on_this_map(cache, say, 'the %s part' % part)          # (2026-12-16) another map loaded: CWBO3_NO_GAME, refused just below
        if not was_made and os.environ.get('CWBO3_NO_GAME'):          # the game is not on this map: it must not be read for it
            why = 'this part was not made yet and needs Cold War running ON THIS MAP: load the map and resume the export'
            done[part] = False
            part_secs[part] = 0.0
            failed_parts.append(dict(part=part, why=why))
            not_yet.insert(0, dict(what='THE %s PART OF THE MAP WAS NOT MADE' % part.upper(), why=why))
            say = _say
            say('\n!! THE %s PART WAS NOT MADE: %s' % (part.upper(), why))
            continue
        trace.begin('part %d of %d: %s' % (parts.index(part) + 1, len(parts), part.upper()), {'models': 'live.run', 'world': 'world.run', 'splines': 'splines.run', 'terrain': 'terrain.run'}.get(part, part))
        if pkg.is_dir() and not o.force:
            say('   already made in this folder (use --force to make it again)')
        elif part == 'models':
            names = [n for n in instances(cache)['names'] if n not in hidden[0]]
            try:
                _c, gh_ = world._mapkit()
            except Exception:          # noqa: BLE001
                gh_ = None
            baked = baked_prefab_names(names, gh_, say)
            if baked:          # asked for by the model the game holds; written under the placement's (short) name
                say('%d placed names are baked prefabs (one model *<name>.map_<id>_16 each): asked for by that model, written under the placed name: %s' % (
                    len(baked), ', '.join(list(baked)[:8])))
                names = [x for n in names for x in (baked.get(n) or [n])]
            pd.mkdir(parents=True, exist_ok=True)
            nf = pd / 'placed_models.json'
            nf.write_text(json.dumps(names), encoding='utf8')
            live.run(Namespace(name=None, glob=None, names_file=str(nf), all=False, limit=None, set=sn, out=str(pd), greyhound=str(exe) if exe else None, largest_lod=False,
                               jobs=model_writers, zip=False, dry_run=False, name_db=name_db, fresh=bool(o.force)), convert, package, say)
        elif part == 'world':
            world.run(Namespace(source=None, materials=[], set=sn, prefix=None, out=str(pd), cell=None, zip=False), convert, package, say)
        elif part == 'splines':
            splines.run(Namespace(source=None, materials=[], cache=str(cache), set=sn, prefix=None, out=str(pd), cell=None, zip=False, fresh=bool(o.force)),
                        convert, package, say)
        elif part == 'terrain':
            # (2026-11-30) the terrain collides only where the world collision is kept: the play area + its margin (playarea.collision_rect)
            from . import playarea
            tplay = play_area_plan(cache, getattr(o, 'play_area', None) or 'auto') if getattr(o, 'play_area', 'auto') != 'off' else None
            trect, tmargin = playarea.terrain_rect(tplay) if tplay is not None else (None, None)
            say('   terrain collision: %s' % ('inside x %.0f .. %.0f, y %.0f .. %.0f (the play area%s + %d units); the rest of the terrain is drawn only' % (
                trect[0], trect[2], trect[1], trect[3], ' = the minimap' if tplay.get('rect_source') == 'minimap' else '', tmargin) if trect else 'all of it (no play area)'))
            # (2026-12-08) the parts made before (models, world, splines): where they touch the ground the drawn terrain is made exact
            contact = [work / p / ('%s_%s_bo3_package' % (name, p)) / 'bo3' for p in ('models', 'world', 'splines')]
            os.environ['CWBO3_TERRAIN_REREAD'] = '1'          # (2026-12-17) an export reads heights and shader inputs from the game, never saved ones
            terrain.run(Namespace(set=sn, out=str(pd), budget=None, material=None, zip=False, cache=str(cache), collide_rect=trect,
                                  contact_from=[c for c in contact if c.is_dir()]), package, say)
        say = _say
        done[part] = pkg.is_dir()
        stand_in = terrain_fallback(pd, sn) if part == 'terrain' and done[part] and not was_made else None
        if done[part] and not was_made:          # the part's LAST act: what it made is recorded, so a resume can tell a finished part from a cut-off one
            part_complete(pd, pkg, stand_in)
        if stand_in:          # made, but with plain materials nobody asked for: the export is not finished, its working files stay so a resume redoes it
            failed_parts.append(dict(part=part, why='IN THE PACKAGE ONLY AS A STAND-IN: the ground shape is there, with plain materials instead of its own shader: ' + stand_in[:300]))
            say('!! THE TERRAIN WAS MADE WITH A STAND-IN (plain materials), not its own shader: %s. The export counts as NOT finished: resume it to make the terrain again.' % stand_in[:300])
        trace.end()
        part_secs[part] = None if was_made else time.time() - t_part
        say('   time: %s %s' % (part, 'was already made by an earlier run' if was_made else 'took ' + clock(part_secs[part])))
        if not done[part]:
            why = next((h.strip() for h in heard if 'NOT EXPORTABLE' in h), None) or next((h.strip() for h in reversed(heard) if h.strip()), 'it made no package and gave no reason')
            if part == 'terrain' and 'NO TERRAIN GRID' in why:          # the map has none: nothing is missing, its ground is in the world part or in placed models
                try:
                    no_terrain.write_text(why + '\n', encoding='utf8')          # this export's own folder (a resume): never kept in the map's cache
                except OSError:
                    pass
                # (2026-12-06, zm_mauer) a map with no drawn world either has its ground in the placed models: said as it is
                where = 'part of the world surfaces' if done.get('world') else 'in the placed models (this map has no drawn world either: Cold War builds its ground from models)'
                not_yet.append(dict(what='terrain', why='this Cold War map has no terrain height grid: its ground is %s, so there is no terrain part to make' % where))
                say('This map has no terrain height grid (its ground is %s): there is no terrain part, and nothing is missing because of it.' % where)
                none_on_map.add(part)
                continue
            if part == 'world' and 'no drawn world' in why:          # (2026-12-06, zm_mauer) zombies / open-world maps: the ground and buildings are
                # placed models, so nothing is missing; counted like 'no terrain grid' (before: INCOMPLETE, and 23 GB of working files kept to resume it)
                not_yet.append(dict(what='world', why='this Cold War map has no drawn world: its ground and buildings are placed models, so there is no world part to make'))
                say('This map has no drawn world (its ground and buildings are placed models): there is no world part, and nothing is missing because of it.')
                none_on_map.add(part)
                continue
            failed_parts.append(dict(part=part, why=why[:400]))
            not_yet.insert(0, dict(what='THE %s PART OF THE MAP WAS NOT MADE' % part.upper(), why=why[:400]))
            say('!! THE %s PART WAS NOT MADE: %s' % (part.upper(), why[:300]))
            continue
        for rep_name in ('world_report.json', 'splines_report.json', 'terrain_report.json'):
            f = pd / sn / rep_name
            if f.is_file():
                for x in json.loads(f.read_text(encoding='utf8')).get('not_exportable_yet') or []:
                    not_yet.append(dict(what='%s: %s' % (part, x.get('what')), why=x.get('why')))
        for f in sorted((pkg / 'bo3' / 'map_source' / '_prefabs').rglob('*.map')) if (pkg / 'bo3' / 'map_source' / '_prefabs').is_dir() else []:
            rel = f.relative_to(pkg / 'bo3' / 'map_source').as_posix()
            if part == 'models' or (part == 'terrain' and not (rel.endswith('_master.map') or rel.endswith('_ground.map'))):
                continue          # the model gallery is not part of the map; of the terrain only its master prefab is placed
            prefabs.append(rel)
        if part == 'models':
            mr = pd / sn / 'material_report.json'
            rows = json.loads(mr.read_text(encoding='utf8')).get('model_report') if mr.is_file() else []
            bo3_models = {r['name']: r['bo3'] for r in rows or [] if r.get('status') == 'written'}
            live_why = {r['name']: 'the game gave it with %s' % r.get('status') for r in rows or [] if r.get('status') != 'written'}
    final = out / (name + '_bo3_package')
    # (2026-12-10, a user closed Cold War when this said "the game is not needed from here on": the volume decals, terrain decal and skirt
    # materials, vehicle bones and the minimap are still read from the running game in the steps below, and were lost)
    say('\nPUTTING THE PACKAGE TOGETHER (KEEP Cold War running on this map until the window says FINISHED: some steps below still read from it)')
    steps = Steps(say)
    game_on_this_map(cache, say, 'putting the package together')          # (2026-12-16) said once here; the steps below that read the game check it
    if final.exists():
        steps.start('removing the package an earlier run left in %s' % final)
        shutil.rmtree(final)
    (final / 'report').mkdir(parents=True)
    files = 0
    for part in parts:
        pkg = work / part / (name + '_' + part + '_bo3_package')
        if pkg.is_dir():
            steps.start('copying the %s part into the package (%s)' % (part, final))
            files += link_tree(pkg / 'bo3', final / 'bo3')[0]
            if (pkg / 'report').is_dir():
                link_tree(pkg / 'report', final / 'report' / part)
    master = final / 'bo3' / 'map_source' / '_prefabs' / name / (name + '_cold_war.map')
    # One name, one definition: what two parts both defined (a material the models and the splines share) stays once, the models' first.
    steps.start('keeping one definition of what two parts both define (reading every definition file of the package)')
    cut, cut_files, cut_rows = fill.dedupe(final / 'bo3', first=[name + '_' + p for p in PARTS])
    steps.start('checking that every placed model is in the package')
    if cut:
        say('%d definitions two parts both had are kept once (%d picture files only the second copies named are left out): listed in report/defined_once.txt' % (cut, cut_files))
        files -= cut_files
        (final / 'report' / 'defined_once.txt').write_text(
            'Definitions that two parts of this map both had. Each is in the package once: the first one stays, the copy was left out.\n'
            'Nothing is renamed: one name, one definition.\n\nkind  name  -  stays in  /  copy left out of\n' +
            ''.join('%s  %s  -  %s  /  %s\n' % r for r in sorted(cut_rows)), encoding='utf8')
    # Every model the map places must be in the package. What the running game did not give is looked for in sets exported earlier (fill.py).
    doc = instances(cache)
    used_names = sorted({doc['names'][int(r[0])] for k in KINDS for r in doc['rows'].get(k) or []} - hidden[0])
    # Models the Map Kit found in NO zone of the game's files (mapkit_core/gamefiles.py, kept in the cache): Cold War ships no model for them
    # and draws nothing there. Not looked for, not counted as missing; said once (the same answer on every run).
    try:
        not_in_game = set(json.loads((cache / 'source' / 'models_not_in_game.json').read_text(encoding='utf8')).get('models') or [])
    except (OSError, ValueError):
        not_in_game = set()
    # (2026-12-05, Express) one model under two letter cases: the Map Kit's list had both xmodel_2D2A0D09D3DCBCD and xmodel_2d2a0d09d3dcbcd (the
    # same asset; Black Ops 3 names are not case sensitive). The models part wrote it once (lower case); the other spelling was then "missing",
    # exported AGAIN from the game files and placed as a second copy under another name. Now the other spelling uses the model already made.
    same_case = case_aliases(used_names, bo3_models)
    if same_case:
        bo3_models.update(same_case)
        say('%d placed names differ from a model already in the package only in letter case: they use that model (%s)' % (
            len(same_case), ', '.join('%s -> %s' % kv for kv in list(same_case.items())[:4])))
    # picture-only vista cards are not looked for as themselves (there is nothing to export): their real building is put in their place below
    wanted = [n for n in used_names if n not in bo3_models and n not in not_in_game
              and not ('no usable level' in str(live_why.get(n, '')) and vista.candidates(n))]
    nig_used = sorted(n for n in used_names if n in not_in_game and n not in bo3_models)
    if nig_used:
        say('%d models the map places are not in the game files at all (Cold War draws nothing there either): left out, not missing: %s' % (len(nig_used), ', '.join(nig_used[:12])))
        not_yet.append(dict(what='%d models the Cold War map places that the game does not ship' % len(nig_used),
                            why='they are in no zone of the game files, so Cold War draws nothing there either; nothing is missing: ' + ', '.join(nig_used[:12])))
    filled, fill_why, fill_notes, exported_now = {}, {}, [], []
    live_only = bool(getattr(o, 'live_only', False))          # the LIVE reference: every model from the running game, nothing filled in
    if wanted and live_only:
        say('LIVE ONLY: %d of %d placed models did not come from the running game; they are NOT filled in from earlier exports or the game files '
            '(this package is the live reference an offline export is compared with): missing_placements.txt lists them' % (len(wanted), len(used_names)))
        not_yet.insert(0, dict(what='LIVE ONLY export', why='%d models the running game did not give are left out on purpose, not filled in' % len(wanted)))
    if wanted and not gallery_only and not live_only:
        if not done.get('models'):
            say('the models step got nothing from the running game: looking in earlier exported sets for all %d placed models' % len(wanted))
        else:
            say('%d of %d placed models did not come from the running game: looking in earlier exported sets' % (len(wanted), len(used_names)))
        steps.start('looking for %d models the running game did not give (earlier exported sets, then the game files)' % len(wanted))
        t_fill = time.time()
        filled, fill_why, fill_notes, fill_texts = fill.take(wanted, fill_paths, final / 'bo3', name + '_models_filled', lambda s, d: package._place(s, d, True), say)
        say('   time: looking in earlier exported sets took %s (%d of %d found there)' % (clock(time.time() - t_fill), len(filled), len(wanted)))
        package.place_techsets(final / 'bo3', fill_texts)
        # The two routes together: what is still missing is exported from the game's files right now by the offline toolkit, when it is set up.
        still = [n for n in wanted if n not in filled]
        if still and getattr(o, 'offline_export', True):
            baked_still = baked_prefab_names(still, None, say)          # the game files hold a baked prefab under its full name; written under the short one
            ask = [x for n in still for x in (baked_still.get(n) or [n])]
            set_dir, off_why, off_note = fill.export_offline(ask, '%s_fill_%s' % (name, time.strftime('%m%d_%H%M%S')), work / 'offline_fill', say)
            back = {f: s for s, fl in baked_still.items() for f in fl}
            off_why = {back.get(k, k): v for k, v in off_why.items()}
            say('   ' + off_note)
            if set_dir is not None:
                more, _why, more_notes, more_texts = fill.take(still, [set_dir], final / 'bo3', name + '_models_offline', lambda s, d: package._place(s, d, True), say)
                package.place_techsets(final / 'bo3', more_texts)
                filled.update(more)
                exported_now = sorted(more)
                fill_notes += more_notes
            for n in still:
                if n in filled:
                    fill_why.pop(n, None)
                elif n in off_why:
                    fill_why[n] = off_why[n]
            if set_dir is None and not off_why:
                not_yet.append(dict(what='exporting the missing models from the game files (the offline route)', why=off_note))
            # (2026-12-02) what is known only by its hash and the offline route could not make: the running game may hold it under a name
            hashed = [n for n in still if n not in filled and n.lower().startswith('xmodel_')]
            if hashed and _game_pid() is not None and not os.environ.get('CWBO3_NO_GAME'):
                got_h, h_texts = fill.fetch_hashed_live(hashed, final / 'bo3', name + '_models_hashed', work / 'hashed_fill', say)
                package.place_techsets(final / 'bo3', h_texts)
                filled.update(got_h)
                for n in got_h:
                    fill_why.pop(n, None)
        bo3_models = dict(bo3_models, **filled)
        files += sum(1 for _ in (final / 'bo3').rglob('*')) - files if filled else 0
        more_case = case_aliases([n for n in wanted if n not in bo3_models], bo3_models)          # the same, for a spelling the fill made under another case
        if more_case:
            bo3_models.update(more_case)
            same_case.update(more_case)
            for n in more_case:
                fill_why.pop(n, None)
            say('%d placed names use a model the fill made under another letter case (%s)' % (len(more_case), ', '.join('%s -> %s' % kv for kv in list(more_case.items())[:4])))
    # Picture-only vista cards (one level, no triangles, an impostor material): the real building they show, placed where each card stands,
    # where it fits the card's space (vista.py). For every map; what has no building or does not fit is said and left out.
    vista_swaps = {}
    cards = sorted(n for n in used_names if n not in bo3_models and 'no usable level' in str(live_why.get(n, '')) and vista.candidates(n))
    if cards and not gallery_only:
        steps.start('putting the real building in place of %d picture-only vista cards' % len(cards))
        real = vista.real_buildings(cards, say)
        need = sorted({b for b in real.values() if b not in bo3_models})
        got, got_bounds = {}, {}
        if need:
            set_dir, v_why, v_note = fill.export_offline(need, '%s_vista_%s' % (name, time.strftime('%m%d_%H%M%S')), work / 'vista_fill', say)
            say('   ' + v_note)
            if set_dir is not None:
                got, _w, _n, v_texts = fill.take(need, [set_dir], final / 'bo3', name + '_models_vista', lambda s, d: package._place(s, d, True), say)
                package.place_techsets(final / 'bo3', v_texts)
                try:
                    rep = json.loads((Path(set_dir) / 'gallery_report.json').read_text(encoding='utf8'))
                    got_bounds = {m['model']: (m['mins'], m['maxs']) for m in rep.get('models') or [] if m.get('mins') and m.get('maxs')}
                except (OSError, ValueError):
                    got_bounds = {}
        lines = []
        for card in cards:
            b = real.get(card)
            if not b:
                lines.append('%s: no real building of this name in the game files: left out' % card)
                continue
            model = bo3_models.get(b) or got.get(b)
            if not model:
                lines.append('%s: its building %s could not be exported: left out' % (card, b))
                continue
            if b in got_bounds:
                ok, n_pl, worst = vista.fits(cache, card, *got_bounds[b])
                if n_pl and ok < n_pl:
                    lines.append('%s: %s does not fit %d of its %d places (%s): left out' % (card, b, n_pl - ok, n_pl, worst))
                    continue
                fit_note = 'fits all %d places' % n_pl if n_pl else 'fit not checked: no stored boxes'
            else:
                fit_note = 'fit not checked: its size is not known'
            vista_swaps[card] = b
            bo3_models[card] = model
            fill_why.pop(card, None)
            live_why.pop(card, None)
            lines.append('%s -> %s (%s)' % (card, b, fit_note))
        say('vista cards: %d of %d replaced by their real building' % (len(vista_swaps), len(cards)))
        for ln in lines:
            say('   ' + ln)
        if vista_swaps:
            not_yet.append(dict(what='%d picture-only vista cards replaced by the real building they show' % len(vista_swaps),
                                why='Cold War draws them as flat pictures with a shader Black Ops 3 does not have; the real 3D building stands in their place: '
                                    + ', '.join('%s -> %s' % kv for kv in sorted(vista_swaps.items()))))
        left_cards = [c for c in cards if c not in vista_swaps]
        if left_cards:
            not_yet.append(dict(what='%d picture-only vista cards left out' % len(left_cards), why='; '.join(ln for ln in lines if ln.split(':')[0] in left_cards)))
    steps.start('writing the map (every placement) and its reports')
    exp_kinds, exp_made = (['fx'] if fx_gallery_only else [] if gallery_only else experimental.wanted(getattr(o, 'experimental', None))), []
    sky_map = None
    if exp_kinds:          # EXPERIMENTAL, only when asked for: lights, placed effects and reflection probes as prefabs of their own
        exp_made, exp_not_yet, _exp_reports = experimental.build(cache, name, final, exp_kinds, say, sky_width=getattr(o, 'sky_width', None))
        sky_map = (_exp_reports.get('sky') or {}).get('map')
        exp_gdts = [g.read_text(encoding='utf8', errors='replace') for g in (final / 'bo3' / 'source_data').glob('%s_cw_*.gdt' % name)]
        shipped = package.place_techsets(final / 'bo3', exp_gdts)          # the custom types the effects / fx props use (scroll, portal) come with the package
        if shipped:
            say('custom material types of the effects and fx props, brought by the package: %s' % ', '.join(shipped))
        # the reflection probes are exported as a prefab of their own but NOT placed in the map (the user's choice, 2026-11-27): add
        # _prefabs/cold_war/<map>/probes/<map>_cw_probes.map in Radiant when they are wanted
        probe_prefabs = [p for p in exp_made if p.lower().endswith('_cw_probes.map')]
        prefabs = list(prefabs) + [p for p in exp_made if p not in probe_prefabs]
        if probe_prefabs:
            say('probes: the prefab is in the package but NOT placed in the map: add it in Radiant when you want them (_prefabs/cold_war/%s/probes/%s)' % (name, Path(probe_prefabs[0]).name))
        not_yet += exp_not_yet
    if not gallery_only and os.environ.get('CWBO3_VOLUME_DECALS', '').lower() not in ('0', 'off', 'no'):
        # the volume decals (part of every export): misc_volume_decal entities in a prefab of their own, with their decal materials (voldecals.py)
        steps.start('writing the volume decals of the map (their materials, then one misc_volume_decal each)')
        game_on_this_map(cache, say, 'the volume decals')          # (2026-12-16) voldecals.py reads nothing from the game under CWBO3_NO_GAME
        from . import voldecals
        try:
            vd_made, vd_not_yet, _vd_report = voldecals.build(cache, name, final, work / 'decals', convert, say)
        except Exception as e:          # noqa: BLE001 - the rest of the map is still made; said where the user looks
            vd_made, vd_not_yet = [], [dict(what='the volume decals', why='the step stopped (%s: %s); the rest of the map is made' % (type(e).__name__, e))]
            say('!! VOLUME DECALS NOT MADE: the step stopped (%s: %s). The rest of the map is made.' % (type(e).__name__, e))
        prefabs = list(prefabs) + vd_made
        not_yet += vd_not_yet
    if not gallery_only and os.environ.get('CWBO3_TERRAIN_DECALS', '').lower() not in ('0', 'off', 'no'):
        # (2026-12-08) the TERRAIN decals (road edges, tire tracks ... Cold War draws into its terrain's texture): straight-down misc_volume_decals
        # whose boxes reach our ground (terrain_decals.py; the terrain part's height grids)
        steps.start('writing the terrain decals of the map (road edges, tire tracks ...: one straight-down misc_volume_decal each)')
        from . import terrain_decals
        try:
            td_made, td_not_yet, _td_report = terrain_decals.build(cache, name, final, work / 'terrain_decals', convert, say, ground=work / 'terrain' / '_work')
        except Exception as e:          # noqa: BLE001 - the rest of the map is still made; said where the user looks
            td_made, td_not_yet = [], [dict(what='the terrain decals', why='the step stopped (%s: %s); the rest of the map is made' % (type(e).__name__, e))]
            say('!! TERRAIN DECALS NOT MADE: the step stopped (%s: %s). The rest of the map is made.' % (type(e).__name__, e))
        prefabs = list(prefabs) + td_made
        not_yet += td_not_yet
    if not gallery_only and os.environ.get('CWBO3_SKIRTS', '').lower() not in ('0', 'off', 'no'):
        # (2026-12-08) model skirts: materials Cold War blends / bends into its terrain get a map-only copy on cw_skirt_<terrain> (skirts.py)
        steps.start('model skirts: the materials Cold War blends into its terrain (blend + bend, the map\'s own skirt type)')
        from . import skirts
        try:
            if no_terrain.is_file():
                # (2026-12-16, Amsterdam: "!! SKIRTS NOT MADE: the package has no terrain material" on a map with no terrain at all) said plainly
                _sk_rep, sk_not_yet = None, []
                say('skirts: this map has no terrain (its ground is part of the world surfaces): no model blends into one, nothing to make')
            else:
                _sk_rep, sk_not_yet = skirts.apply(final, name, cache, work / 'skirts', say)
        except Exception as e:          # noqa: BLE001 - the rest of the map is still made; said where the user looks
            sk_not_yet = [dict(what='the model skirts (blend into the terrain)', why='the step stopped (%s: %s); the rest of the map is made' % (type(e).__name__, e))]
            say('!! SKIRTS NOT MADE: the step stopped (%s: %s). The rest of the map is made.' % (type(e).__name__, e))
        not_yet += sk_not_yet
    if not gallery_only and os.environ.get('CWBO3_EXTRAS', '').lower() not in ('0', 'off', 'no'):
        # (2026-12-09) Cold War's detail colour + weather grime on map-only copies of the cw_lit_extra types (extras.py)
        steps.start('detail colours and weather grime: what the Cold War materials add on BO3 (the cw_lit_extra types)')
        from . import extras
        try:
            _ex_rep, ex_not_yet = extras.apply(final, name, cache, work / 'extras', say)
        except Exception as e:          # noqa: BLE001 - the rest of the map is still made; said where the user looks
            ex_not_yet = [dict(what='detail colours and weather grime', why='the step stopped (%s: %s); the rest of the map is made' % (type(e).__name__, e))]
            say('!! EXTRAS NOT MADE: the step stopped (%s: %s). The rest of the map is made.' % (type(e).__name__, e))
        not_yet += ex_not_yet
    model_groups = {}
    # Black Ops 3's static model limit and the play area (playarea.py; 2026-11-29 Nuketown: 82,398 static placements against 65,536). Said every time.
    play = None if gallery_only else play_area_plan(cache, getattr(o, 'play_area', None) or 'auto', other=other_static_models(work, name))
    play_count = {}
    if play is not None:
        from . import playarea
        for line in playarea.report_lines(play):
            say(line)
        if play['cut']:
            (final / 'left_out_play_area.txt').write_text(playarea.left_out_text(play), encoding='utf8')
            not_yet.append(dict(what='%s static placements outside the play area (%s foliage)' % (format(len(play['cut']), ','), format(play['foliage_cut'], ',')),
                                why='left out ON PURPOSE to fit Black Ops 3\'s static model limit of %s: left_out_play_area.txt lists them' % format(playarea.LIMIT, ',')))
        elif play['over']:
            not_yet.insert(0, dict(what='%s static placements: OVER Black Ops 3\'s limit of %s' % (format(play['before'], ','), format(playarea.LIMIT, ',')),
                                   why='"Play area" was off: the map will not compile as it is; export with Play area: Auto, or cut in the Map Kit viewer'))
    placed, left = (0, {}) if gallery_only else cold_war_prefab(master, name, cache, bo3_models, prefabs, hidden, hidden_count, model_groups,
                                                                 play['cut'] if play else frozenset(), play_count)
    # (2026-12-10, Satellite: "no prefab or GDT folder" again) AFTER the map prefab is written: it ran before it, so an export never had
    # placements to recolour (a patch, on a finished package, did). The step's own trace line keeps its place in the log.
    if not gallery_only and os.environ.get('CWBO3_COLOUR_SETS', '').lower() not in ('0', 'off', 'no'):
        # (2026-12-09) Cold War's per-placement material colours (oil drums, mailboxes: mco overrides baked per placement) as copies (colour_sets.py)
        steps.start('per-placement colours: the placements Cold War colours on their own (model + material copies)')
        from . import colour_sets
        try:
            _cs_rep, cs_not_yet = colour_sets.apply(final, name, cache, work / 'colour_sets', say)
        except Exception as e:          # noqa: BLE001 - the rest of the map is still made; said where the user looks
            cs_not_yet = [dict(what='per-placement material colours', why='the step stopped (%s: %s); the rest of the map is made' % (type(e).__name__, e))]
            say('!! COLOUR SETS NOT MADE: the step stopped (%s: %s). The rest of the map is made.' % (type(e).__name__, e))
        not_yet += cs_not_yet
    if os.environ.get('CWBO3_UV_PRECISION', '').lower() not in ('0', 'off', 'no'):
        # (2026-12-13, Raid's terrace tiles jogged in game, right in Radiant) BO3 keeps model UVs as half floats: world pieces' UVs far from 0 moved
        # by whole repeats toward 0 (uv_repair.recentre_tree), after the colour copies (they append material records, the UVs stay theirs)
        steps.start('UV precision: world UVs moved near 0 (BO3 keeps model UVs as half floats)')
        try:
            from . import colour_sets, uv_repair
            # (2026-12-13, Hybs) UVs that are not numbers stop the linker; (2026-12-16) both checks in ONE read of each model file
            uv_repair.check_tree(final / 'bo3' / 'model_export', colour_sets.gdt_entries(final / 'bo3' / 'source_data', deep=True), say)
        except Exception as e:          # noqa: BLE001 - said where the user looks; the map is still made
            not_yet.append(dict(what='UV precision of the world pieces', why='the step stopped (%s: %s): far UVs shear in game' % (type(e).__name__, e)))
            say('!! UV PRECISION NOT DONE: %s: %s. The map is made; tiles far from the map centre may shear in game.' % (type(e).__name__, e))
        from . import umbra_roles
        if umbra_roles.wanted():          # (2026-12-16) TAKEN OUT (card row removed): said where the user looks, nothing is changed
            say('!! CWBO3_UMBRA_ROLES IS TAKEN OUT (2026-12-16): ' + umbra_roles.RETIRED + ' Nothing was changed; remove the switch.')
    not_shipped = {n: c for n, c in left.items() if n in not_in_game}          # nothing to place: the game has no such model
    left = {n: c for n, c in left.items() if n not in not_in_game}
    groups_file = None
    if model_groups:          # script models with a name: the script that hides what the game spawns, and a list a person can read
        rel, using, zone_line, text = groups_script(name, kind, model_groups)
        gs = final / 'usermap_scripts' / rel
        gs.parent.mkdir(parents=True, exist_ok=True)
        gs.write_text(text, encoding='utf8', newline='')
        groups_file = dict(file='usermap_scripts/' + rel, to=rel, using=using, zone=zone_line)
        n_sm = sum(v['count'] for v in model_groups.values())
        n_hid = sum(v['count'] for v in model_groups.values() if v['hidden'])
        ns = name + '_cw_groups'
        lines_ = ['Models of %s that a SCRIPT can reach. They are script models with a name (targetname); each group has a layer of its own in Radiant.' % name, '',
                  'install.bat puts the script  usermaps\\%s\\%s  in place and adds it to the map (one line in the zone file, one #using line in the map\'s script).' % (name, rel.replace('/', '\\')),
                  'From your own script:   %s::show_group( "name" );   %s::hide_group( "name" );   %s::show_spawned_model( "model name" );' % (ns, ns, ns), '',
                  'models  at the start  group (targetname)', '------  ------------  ------------------']
        for g, v in sorted(model_groups.items(), key=lambda kv: (-kv[1]['count'], kv[0])):
            lines_.append('%6d  %-12s  %s' % (v['count'], 'HIDDEN' if v['hidden'] else 'shown', g))
            if v['hidden']:          # what the game spawns: which models, so one kind can be shown again
                lines_ += ['        %6d  %s' % (c, m) for m, c in sorted(v['models'].items(), key=lambda kv: (-kv[1], kv[0]))[:60]]
        lines_ += ['', '"%s" is everything the game itself spawns where it stands in Cold War (creatures, pick-ups, seasonal props): hidden at the start, because' % SPAWNED,
                   'in Cold War a script decides when each of them is there. The named groups are Cold War\'s own names; the map data does not say which of them',
                   'start hidden, so they are shown: the script has a ready line for each (take the // away).']
        if n_hid:          # (2026-12-06) not placed: Black Ops 3's 1,024 game entities
            lines_ += ['', 'The %d models of "%s" are in the prefab  _prefabs/cold_war/%s/preview/%s_cw_spawned.map, which the map does NOT place: Black Ops 3 has' % (n_hid, SPAWNED, name, name),
                       '1,024 game entities, and with them a map stops ("G_Spawn: no free entities"). Add that prefab in Radiant (or copy the models you want',
                       'out of it) to have them; show_spawned_model() then reaches them.']
        n_sm -= n_hid          # what the map places as script models
        if n_sm > SCRIPT_MODEL_BUDGET:
            lines_ += ['', '!! %d SCRIPT MODELS: Black Ops 3 has a limit on entities. If the map does not start ("no free entities" or the like), delete the layer' % n_sm,
                       '   "%s spawned by the game (hidden at the start)" in Radiant, or the biggest group above, and compile again.' % name]
        (final / 'model_groups.txt').write_text('\n'.join(lines_) + '\n', encoding='utf8')
        say('script models: %d the game spawns itself are in their own prefab, NOT placed (BO3\'s 1,024 game entities); %d in %d named groups are placed and shown '
            '(model_groups.txt; the script is installed with the map)' % (n_hid, n_sm, sum(1 for v in model_groups.values() if not v['hidden'])))
        if n_sm > SCRIPT_MODEL_BUDGET:
            say('!! %d SCRIPT MODELS in this map: Black Ops 3 has a limit on entities. model_groups.txt says what to delete if the map does not start.' % n_sm)
            not_yet.append(dict(what='%d script models (hidden / named model groups)' % n_sm, why='more than %d: Black Ops 3 has a limit on entities; model_groups.txt says which layer to delete if the map does not start' % SCRIPT_MODEL_BUDGET))
    gallery_prefab = '_prefabs/%s_models/%s_models_gallery.map' % (name, name)
    has_gallery = with_gallery and (final / 'bo3' / 'map_source' / Path(gallery_prefab)).is_file()
    if with_gallery and not has_gallery:
        not_yet.append(dict(what='the gallery map', why='the models part wrote no gallery prefab (no model was exported)'))
    total, missing = placed + sum(left.values()), sum(left.values())
    missing_rows = [dict(model=n, placements=c, why='; '.join(x for x in (live_why.get(n) or ('the running game gave no model of this name' if done.get('models') else 'nothing came from the running game'), fill_why.get(n)) if x))
                    for n, c in sorted(left.items(), key=lambda kv: (-kv[1], kv[0]))]
    headline = ('INCOMPLETE: %d of %d placements of the Cold War map are NOT in this map (%d models could not be exported; missing_placements.txt lists them)' % (missing, total, len(left))
                if left else 'COMPLETE: all %d placements of the Cold War map are in this map' % total)
    if not_shipped:
        headline += ' (%d more placements of %d models are not counted: the game does not ship those models, so Cold War draws nothing there either)' % (
            sum(not_shipped.values()), len(not_shipped))
    n_hidden = sum(hidden_count.values())
    if n_hidden:          # left out on purpose: not "missing", but said just as plainly
        headline += '. %d placements of %d models hidden in the viewer were left out on purpose (left_out_on_purpose.txt)' % (n_hidden, len(hidden_count))
        (final / 'left_out_on_purpose.txt').write_text(
            '%d placements of %d models are not in this map because they were hidden in the Map Kit viewer when it was exported.\n'
            'To have them: show them again in the viewer (or tick "Export hidden things too") and export again.\n\nplacements  model\n' % (n_hidden, len(hidden_count)) +
            ''.join('%10d  %s\n' % (c, n) for n, c in sorted(hidden_count.items(), key=lambda kv: (-kv[1], kv[0]))), encoding='utf8')
    if failed_parts:          # a whole part is missing: said in the headline, in a file of its own, in the read-me and by the installer
        names_ = ', '.join(f['part'] for f in failed_parts)
        headline = ('INCOMPLETE: NOT MADE: %s. ' % names_) + (headline[len('INCOMPLETE: '):] if left else 'All %d placements are in the map, but it is not the whole map (missing_parts.txt says why)' % total)
        (final / 'missing_parts.txt').write_text(
            'These parts of the Cold War map are NOT in this package:\n\n' + ''.join('%s\n    %s\n\n' % (f['part'].upper(), f['why']) for f in failed_parts) +
            'What each part is: models = every placed model; world = walls, floors and other geometry that is not a model; splines = cables, pipes, rails;\n'
            'terrain = the ground. A part that is missing leaves that part of the map empty in Radiant. Export again with Cold War running on the map;\n'
            'if the same part fails again, the reason above is what to report.\n', encoding='utf8')
    if left:
        (final / 'missing_placements.txt').write_text(
            '%d of %d placements of the Cold War map are NOT in this map.\n%d models could not be exported; where each of them stands in Cold War, nothing is drawn in Black Ops 3.\n\n'
            'placements  model  -  why\n' % (missing, total, len(left)) + ''.join('%10d  %s  -  %s\n' % (r['placements'], r['model'], r['why']) for r in missing_rows) +
            '\nHow to get them: load the map in Cold War and export again (a model must be loaded in the game to be read), or export the map\'s models\n'
            'with the offline exporter and give that set to the export (--fill-from, or "offline_sets" in the plugin\'s tools/local_paths.json).\n', encoding='utf8')
        not_yet.insert(0, dict(what='%d of %d placements (%d models): listed one by one in missing_placements.txt' % (missing, total, len(left)),
                               why='their model could not be exported: ' + ', '.join('%s (%d)' % (r['model'], r['placements']) for r in missing_rows[:12]) + (' ...' if len(missing_rows) > 12 else '')))
    for note in fill_notes[:40]:
        not_yet.append(dict(what='a model taken from an earlier exported set', why=note))
    rest = [x for x, k in (('lights', 'lights'), ('effects', 'fx'), ('reflection probes', 'probes')) if k not in exp_kinds]
    rest += [] if 'entities' in exp_kinds else ['map entities and sounds (triggers, volumes, structs, spawns, sound emitters: Extras chip "Entities + sounds")']
    rest += [] if want_clutter else ['clutter props (oil cans, hub caps, grass, cacti: Extras chip "Clutter")']
    for fixed in ('vehicles that move or break (they are placed whole and static)', ', '.join(rest + ['scripts of the Cold War map']) + (' (lights, effects and probes can be asked for as EXPERIMENTAL parts)' if rest else ''), 'collision in Radiant itself (the terrain patches and Radiant brushes collide; models and world pieces are drawn only: the world collision is injected, see COLLISION READ ME.txt when the package has one)'):
        not_yet.append(dict(what=fixed, why='not part of this export yet'))
    # Collision is not something Radiant shows: it is injected into the compiled map. The package carries it with the injector and a read-me
    # when it can be read: from a package made earlier (--collision FILE.npz), or from the game files by the offline toolkit.
    collision_info, zone, world_npz = None, None, None
    wr = work / 'world' / (name + '_world') / 'world_report.json'
    if wr.is_file():
        try:
            zone = json.loads(wr.read_text(encoding='utf8')).get('map')
        except ValueError:
            zone = None
    if not zone:          # (2026-12-06, zm_mauer) a map with no drawn world has no world report: the zone comes from the map id, as for the entities
        try:
            from . import vehicles
            zone, _why_zone = vehicles.zone_for(cache)
            if zone:
                say('collision: the Cold War name of the map is %s (from the map id; this map has no world part to say it)' % zone)
        except Exception:          # noqa: BLE001 - the collision step then says why it is not made
            zone = None
    steps.start('collision (read from the game files, not from the running game)')
    want = getattr(o, 'collision', None)
    if gallery_only or want == 'off':
        pass
    else:
        from . import playarea
        keep_rect = playarea.collision_rect(play) if play is not None and getattr(o, 'play_area', 'auto') != 'off' else None
        if keep_rect:
            say('collision: kept in the play area + %d units (x %.0f .. %.0f, y %.0f .. %.0f); placements outside it are left out and listed' % (
                play['rect'][0] - keep_rect[0], keep_rect[0], keep_rect[2], keep_rect[1], keep_rect[3]))
        # (2026-12-17, cp_ger_hub: an earlier run's main-menu collision was taken from the cache) read fresh from the game files every export
        npz, why_not = (Path(want), None) if want else (collision.make_package(zone, work / 'collision', say, keep_rect) if zone else (None, 'the Cold War name of the map is not known (the world part says it)'))
        world_npz = npz          # the world collision alone (before any terrain is added): the floors under terrain_floors
        if npz is not None and Path(npz).is_file():
            try:          # (2026-12-07) terrain drawn non-colliding: its collision goes into the injection (collision.add_terrain)
                npz, tline = collision.add_terrain(npz, work / 'terrain', work / 'collision_terrain', final, say)
                if tline:
                    say(tline)
            except Exception as e:          # noqa: BLE001 - said where the user looks: the drawn terrain then has no collision
                say('!! THE TERRAIN COLLISION WAS NOT ADDED to the injection: %s: %s - the terrain is drawn non-colliding, so players fall through it' % (type(e).__name__, e))
            collision_info = collision.add_to_package(final, npz, [name], zone or Path(npz).name.split('-world-collision')[0], say)
            say('collision: %s triangles in %s pieces from the game files -> inject_collision.bat (the map must be compiled, lit and linked first: COLLISION READ ME.txt)' % (
                collision_info['triangles'], collision_info['pieces']))
            not_yet.append(dict(what='collision of props and rocks (the small shapes of static models)', why='not decoded safely yet: the collision package has walls, floors and clips only' +
                                (' (%s triangles of prop shapes left out)' % format(collision_info['prop_shape_triangles_left_out'], ',') if collision_info.get('prop_shape_triangles_left_out') else '')))
        else:
            why_text = str(why_not or 'the file given with --collision was not found')
            # said here, where the user looks, not only in the READ ME (mp_sm_amsterdam 2026-11-27: it failed and the log showed only "done in 78 s")
            say('!! COLLISION NOT MADE: this package has no inject_collision.bat. Why: %s' % why_text)
            not_yet.append(dict(what='the collision package (inject_collision.bat)', why='NOT EXPORTABLE YET on this install: ' + why_text))
        # (2026-12-07, the user: "I want the clipmap prefab etc so I can place them" -> every export) the clip map as a Radiant prefab with
        # the climb pieces (ladders, mantles, mount as BO3's own tools); placed by the map prefab (2026-12-07, mp_icbm)
        if zone:
            try:
                from . import clipmap_prefab
                pkg_npz = next(iter(sorted((final / 'installer' / 'collision').glob('*-world-collision.npz')) + sorted((final / 'collision').glob('*-world-collision.npz'))), None)
                cm = clipmap_prefab.make(final, name, zone, work / 'clipmap', say, package_npz=pkg_npz)
                if not cm.get('made'):
                    not_yet.append(dict(what='the clip map prefab (collision/<map>_clipmap.map)', why='NOT MADE: ' + str(cm.get('why'))))
            except Exception as e:          # noqa: BLE001 - said where the user looks; the rest of the export goes on
                say('!! CLIP MAP PREFAB NOT MADE: %s: %s' % (type(e).__name__, e))
                not_yet.append(dict(what='the clip map prefab (collision/<map>_clipmap.map)', why='NOT MADE: %s' % e))
    if not gallery_only and os.environ.get('CWBO3_GLOW_GLASS', '').lower() not in ('0', 'off', 'no'):
        # (2026-12-08) lamp glass lit by a Cold War light inside its fixture glows (glow_glass.py): after the map's placements and lights are written
        steps.start('lamp glass lit from inside its fixture (Cold War lights it through its backlight; BO3 needs it to glow)')
        from . import glow_glass
        try:
            _gg_rep, gg_not_yet = glow_glass.apply(final, name, cache, work / 'glow_glass', say)
        except Exception as e:          # noqa: BLE001 - the rest of the map is still made; said where the user looks
            gg_not_yet = [dict(what='lamp glass lit from inside its fixture', why='the step stopped (%s: %s); the glass stays backlit (dark in BO3)' % (type(e).__name__, e))]
            say('!! GLASS LIT FROM INSIDE NOT CHANGED: the step stopped (%s: %s). The rest of the map is made.' % (type(e).__name__, e))
        not_yet += gg_not_yet
    if not gallery_only and cache and terrain_floors.enabled():
        # (2026-12-13, mp_drive's plaza: "terrain poking out ... blocky and looks bad") terrain under a Cold War floor goes a few units down and
        # loses its lift there, so the floor always draws on top; floor edges keep their heights (terrain_floors.py)
        steps.start('terrain under floors: lowered so the floor draws on top')
        try:
            tf_rep = terrain_floors.apply(final, name, world_npz, say)
            if tf_rep.get('not_done'):
                not_yet.append(dict(what='terrain under floors', why='NOT checked: ' + tf_rep['not_done'] + "; where the terrain runs at a floor's height the two may flicker"))
        except Exception as e:          # noqa: BLE001 - the rest of the map is still made; said where the user looks
            say('!! TERRAIN UNDER FLOORS NOT LOWERED: %s: %s. The terrain may show through floors it runs level with.' % (type(e).__name__, e))
            not_yet.append(dict(what='terrain under floors', why='the step stopped (%s: %s)' % (type(e).__name__, e)))
    # Every material type the map's materials use is the game's own or comes with the package; one that does neither is named, never passed over.
    steps.start('checking material types, writing the read-me, the reports and the installer')
    # (2026-12-10) every custom type the package's GDTs use and the plug-in has comes with the package, whichever step added it (a step that
    # gave materials a type after the types were copied left the package unusable on another PC: cw_lit_extra_dc / _vc on a user's Nuketown)
    try:
        sd = final / 'bo3' / 'source_data'
        package.place_techsets(final / 'bo3', [g.read_text(encoding='utf8', errors='replace') for g in sorted(sd.rglob('*.gdt'))] if sd.is_dir() else [])
    except Exception as e:          # noqa: BLE001 - the check below names what is still missing
        say('!! the custom material types could not all be copied into the package (%s: %s)' % (type(e).__name__, e))
    types = package.material_types(final / 'bo3')
    types_lines, types_missing = package.write_types_note(final, types)
    if types['shipped']:
        say('custom material types brought by the package (definition + shader source, installed by install.bat): %s' % ', '.join(x['type'] for x in types['shipped']))
    if types_missing:
        say('!! material types that are not part of Black Ops 3 and not in this package: %s (custom_material_types.txt says how to bring them)' % ', '.join(types_missing))
        not_yet.insert(0, dict(what='%d custom material types the package uses but does not bring: %s' % (len(types_missing), ', '.join(types_missing)),
                               why='on a PC that does not already have them, materials of these types do not work: see custom_material_types.txt'))
    # (2026-12-05) the map template install.bat makes the map from: the card's "Map template" (--template), else the game's own Mod Level for
    # the name's kind (zm_ / mp_). A template of the other kind, or one this PC does not have, falls back to Mod Level: said (templates.choose)
    from . import templates as _tpl
    template, tpl_line = _tpl.choose(kind, getattr(o, 'template', None))
    say(tpl_line)
    # the maps install.bat creates: the Cold War map, and/or a gallery map that places every exported model once, in rows (to look at models and materials)
    script_fx_file = None
    sfx = ((_exp_reports.get('fx') or {}).get('script_effects') or []) if exp_kinds else []
    if sfx and not gallery_only:          # the effects only Cold War's scripts start: registered, never played
        rel, using, zone_lines, text = script_fx_script(name, kind, sfx, fx_lightdefs(final, name))
        gs = final / 'usermap_scripts' / rel
        gs.parent.mkdir(parents=True, exist_ok=True)
        gs.write_text(text, encoding='utf8', newline='')
        script_fx_file = dict(file='usermap_scripts/' + rel, to=rel, using=using, zone=zone_lines, effects=len(sfx))
    maps = [] if gallery_only else [dict(name=name, kind=kind, template=template, prefab='_prefabs/%s/%s_cold_war.map' % (name, name), what='the Cold War map', script=groups_file, script_fx=script_fx_file, sky=sky_map)]
    if has_gallery:
        maps.append(dict(name=name if gallery_only else name + '_gallery', kind=kind, template=template, prefab=gallery_prefab, what='gallery: every model once, in rows'))
    if fx_gallery_only:          # every effect the map places or its scripts start, once each, in rows (fx_gallery.txt says which is where)
        from . import fxplace
        fxg = fxplace.fx_gallery(final, name, sfx)
        if fxg:
            maps.append(dict(name=name, kind=kind, template=template, prefab=fxg, what='effects gallery: every effect once, in rows (fx_gallery.txt)'))
            say('effects gallery: %s (every effect once, in rows; fx_gallery.txt lists them by row and column)' % fxg)
        else:
            not_yet.append(dict(what='the effects gallery', why='the map has no decoded effects in its cache (read the map with the game on it, then export again)'))
    # ONE layout for every package: game -> map -> use (layout.py). Files are moved and every reference to them is rewritten.
    steps.start('sorting the package: cold_war -> %s -> models / world / lights / fx / preview ...' % name)
    from . import layout
    fix = layout.apply(final, name, say)
    maps = json.loads(fix(json.dumps(maps)))
    prefabs = [fix(p) for p in prefabs]
    exp_made = [fix(p) for p in exp_made]
    if script_fx_file:
        script_fx_file = json.loads(fix(json.dumps(script_fx_file)))
    try:          # the 260-character limit: in the package where it is, and once installed (said, never hidden)
        from . import bo3find
        pl = layout.path_lengths(final, bo3find.game_folder())
        say('paths: the longest is %d characters here, %d once installed into Black Ops III (Windows and Black Ops 3\'s tools stop at %d)'
            % (pl['longest'], pl['longest_installed'], layout.LIMIT))
        if pl['installed_at_limit']:
            not_yet.insert(0, dict(what='%d files would have paths of %d+ characters once installed' % (pl['installed_at_limit'], layout.LIMIT),
                                   why='Black Ops 3\'s tools cannot open them: install into a Black Ops III folder with a shorter path (longest: %s)' % pl['worst']))
            say('!! %d files would be %d+ characters long once installed (longest: %s)' % (pl['installed_at_limit'], layout.LIMIT, pl['worst']))
        if pl['at_limit']:
            say('   %d files of the package are %d+ characters long where it is: it works here; on a PC without Windows\' long-path setting copy the '
                'package to a shorter folder before opening it by hand (install.bat handles long paths itself)' % (pl['at_limit'], layout.LIMIT))
    except Exception as e:          # noqa: BLE001 - said; the package is made either way
        say('   (the path lengths could not be measured: %s)' % e)
    broken_refs = layout.check(final, name)
    if broken_refs:          # a reference that points nowhere is a missing texture, model, prefab or effect in Radiant: said, never hidden
        say('!! %d references point at a file that is not in the package (report/broken_references.txt), e.g. %s' % (
            len(broken_refs), '; '.join('%s -> %s' % r for r in broken_refs[:4])))
        (final / 'report' / 'broken_references.txt').write_text(''.join('%s  ->  %s\n' % r for r in broken_refs), encoding='utf8')
        not_yet.insert(0, dict(what='%d references to files that are not in the package' % len(broken_refs), why='report/broken_references.txt lists each; those textures / models / prefabs / effects are missing in Radiant'))
    try:          # (2026-12-01) BO3 reveal decals cut by alphaRevealMap only: bake each decal's shape into it (revealbake.py)
        from . import revealbake
        revealbake.run(final, name, say)
    except Exception as e:          # noqa: BLE001 - said; decals then draw their whole card, as before
        say('!! DECAL SHAPES NOT BAKED (%s: %s): reveal decals may draw their whole card' % (type(e).__name__, e))
        not_yet.append(dict(what='decal shapes of reveal decals', why='the bake stopped: %s' % e))
    if 'siege' in exp_kinds and not game_on_this_map(cache, say, 'the animated props (siege)'):
        say('!! EXPERIMENTAL SIEGE ANIMATIONS NOT MADE: Cold War is not on this map (see above): the animated props stay still')
        not_yet.append(dict(what='the animated props (experimental siege animations, asked for)', why='NOT MADE: Cold War was not on this map any more: load it and export again'))
    elif 'siege' in exp_kinds:          # EXPERIMENTAL (2026-12-02): animated props as Black Ops 3 siege models + animations (siege.py), asked for by name only
        try:
            from . import siege
            led = siege.for_package(final, name, cache, say)
            if led is None:
                not_yet.append(dict(what='the animated props (experimental siege animations, asked for)', why='NOT MADE: see the lines above'))
            elif led.get('missing'):
                not_yet.append(dict(what='%d animated props stay still' % len(led['missing']), why='; '.join('%s: %s' % m for m in led['missing'][:6])))
        except Exception as e:          # noqa: BLE001 - said; the props stay still models, as before
            say('!! EXPERIMENTAL SIEGE ANIMATIONS NOT MADE (%s: %s): the animated props stay still' % (type(e).__name__, e))
            not_yet.append(dict(what='the animated props (experimental siege animations)', why='the step stopped: %s' % e))
    try:          # (2026-12-06) vehicles posed by their map entry (br. / bt. bone keys: open doors, dropped tailgates): posed model copies
        from . import vehicle_poses
        vrep = vehicle_poses.apply(final, name, cache, say)
        for x in vrep.get('left') or []:
            not_yet.append(dict(what='a posed vehicle left in its resting pose', why=x))
    except Exception as e:          # noqa: BLE001 - said; the vehicles stay in their resting pose, as before
        say('!! VEHICLE POSES NOT BAKED (%s: %s): open doors / dropped tailgates stay shut' % (type(e).__name__, e))
        not_yet.append(dict(what='vehicle poses (open doors, tailgates, windshields)', why='the step stopped: %s' % e))
    try:          # (2026-12-06) ropes / wires: BO3 rope entities with the end points decoded from the map's zone (ropes.py)
        from . import ropes
        rrep = ropes.apply(final, name, cache, say)
        for x in rrep.get('lost') or []:
            not_yet.append(dict(what='ropes', why=x))
    except Exception as e:          # noqa: BLE001 - said; the map has no ropes, as before
        say('!! ROPES NOT WRITTEN (%s: %s)' % (type(e).__name__, e))
        not_yet.append(dict(what='ropes / wires', why='the step stopped: %s' % e))
    if maps and not gallery_only and 'entities' not in exp_kinds:          # (2026-12-06) EXPERIMENTAL, asked for by name only while it is tested
        say('map entities and sounds: NOT made (the Extras chip "Entities + sounds" / --experimental entities is off): only the template\'s own '
            'spawns and the placed models, as before 2026-12-06')
    if maps and not gallery_only and 'entities' in exp_kinds:
        try:          # (2026-12-06) the entity translator: triggers, volumes, structs, spawns, sound pieces by rules/cw_entity_recipes.json
            from . import entity_translate
            erep = entity_translate.apply(final, name, cache, say, kind=kind)
            for x in erep.get('lost') or []:
                not_yet.append(dict(what='map entities (triggers, structs, spawns)', why=x))
        except Exception as e:          # noqa: BLE001 - said; the map has no translated entities, as before
            say('!! MAP ENTITIES NOT TRANSLATED (%s: %s)' % (type(e).__name__, e))
            not_yet.append(dict(what='map entities (triggers, structs, spawns, sound pieces)', why='the step stopped: %s' % e))
        from . import glass_entities
        if glass_entities.mode():          # (2026-12-12) TEST switch (card: Advanced options > Entities > "Glass panes (test)"): 1 = breakable (12-13), solid
            try:
                glass_entities.apply(final, name, cache, say)
            except Exception as e:          # noqa: BLE001 - said; the windows stay open, as before
                say('!! GLASS PANES NOT PLACED (%s: %s)' % (type(e).__name__, e))
                not_yet.append(dict(what='window glass (test)', why='the step stopped: %s' % e))
        else:
            say('window glass: Cold War\'s glass entities are NOT placed (switched off: Advanced options > Entities > "Glass panes" / CWBO3_GLASS=0)')
        from . import shadow_brushes
        if shadow_brushes.wanted():          # (2026-12-14) TEST switch (card: Advanced options > Lights and sky > "Shadow boxes as shadowcaster brushes")
            try:
                shadow_brushes.apply(final, name, say)
            except Exception as e:          # noqa: BLE001 - said; the shadow boxes stay drawn-nothing, as before
                say('!! SHADOW CASTER BRUSHES NOT MADE (%s: %s)' % (type(e).__name__, e))
                not_yet.append(dict(what='shadow caster brushes (test)', why='the step stopped: %s' % e))
        try:          # (2026-12-06) Cold War's own sounds for the emitters, rooms, step / bump triggers; switches the parked pieces on (audio.py)
            from . import audio
            srep = audio.apply(final, name, cache, say, kind=kind)
            if srep.get('map_json'):
                maps[0]['sound'] = srep['map_json']
            for x in srep.get('lost') or []:
                not_yet.append(dict(what='map sounds', why=x))
        except Exception as e:          # noqa: BLE001 - said; the sound pieces stay parked, as before
            say('!! MAP SOUNDS NOT MADE (%s: %s): the sound emitters, rooms and step / bump triggers stay switched off' % (type(e).__name__, e))
            not_yet.append(dict(what='map sounds (emitters, rooms, step / bump triggers)', why='the step stopped: %s' % e))
    # (2026-12-10, Satellite: "54 effect sounds were not brought") AFTER the sound step: it ran in the step before it and emptied every
    # placeholder before the sounds were fetched. Only what the sound step did not bring is taken out (it would name a missing alias).
    try:
        from . import audio as _au
        if _au.empty_fx_placeholders(final, say):
            not_yet.append(dict(what='sounds some effects play', why='not brought (the "Entities + sounds" extra is off, or in no sound bank): those effects are silent'))
    except Exception as e:          # noqa: BLE001
        say('!! effect sound placeholders could not be checked (%s: %s)' % (type(e).__name__, e))
    if maps and not gallery_only and kind == 'mp':          # (2026-12-02) the minimap, as Treyarch's mp_combine (minimap.py)
        try:
            from . import minimap, vehicles
            mm = minimap.build(final, name, cache, vehicles.zone_for(cache)[0] or name, say)
            if mm:
                maps[0]['minimap'] = mm
            else:
                not_yet.append(dict(what='the minimap', why='NOT made: see the lines above (the HUD minimap stays blank)'))
        except Exception as e:          # noqa: BLE001 - said; the map is made without it
            say('!! MINIMAP NOT MADE (%s: %s): the HUD minimap stays blank' % (type(e).__name__, e))
            not_yet.append(dict(what='the minimap', why='the step stopped: %s' % e))
    try:          # (2026-12-02) the sea in BO3's water_shore: world UVs on its meshes, the coastline picture mapped back (sea.py)
        from . import sea
        sea_rep = sea.apply(final, name, say)
        for x in sea_rep.get('left') or []:
            not_yet.append(dict(what='the sea', why=x))
        if sea_rep.get('materials'):
            not_yet.append(dict(what='the sea: waves flattened near the camera, shore waves', why='Cold War does both; BO3\'s water_shore has no input for them (a custom vertex shader would be needed)'))
    except Exception as e:          # noqa: BLE001 - said; the sea keeps its own UVs
        say('!! THE SEA STEP STOPPED (%s: %s): the sea keeps its Cold War UVs, so its normal tiling and waves are not right' % (type(e).__name__, e))
        not_yet.append(dict(what='the sea (world UVs)', why='the step stopped: %s' % e))
    if maps and not gallery_only:          # the template's sky box is tiny: install.bat swaps it for one that encloses what the package places
        from . import skybox
        sb = skybox.for_package(final, name, say, cache=cache)
        maps[0]['sky_box'] = sb
        if not sb:
            not_yet.insert(0, dict(what='the sky box', why='nothing could be measured: the template\'s small sky box stays and cuts away ground below z -64 or beyond 2080 units'))
        elif any(sb['outside_by']):
            not_yet.append(dict(what='%s units of the map on x / y / z' % sb['outside_by'], why='beyond the +-65536 sky walls Black Ops 3 maps use: cut away when the map compiles'))
        # the template's sun / umbra / fps-tool volumes cover its 4096-unit room: sized like Treyarch's (sun = sky box, umbra = play area)
        maps[0]['volumes'] = skybox.volumes(final, sb, (play or {}).get('rect'), say)
        if not (maps[0]['volumes'] or {}).get('volume_sun'):          # (2026-12-04) the only case left where the template's size stays: said in the summary
            not_yet.append(dict(what='the size of the sun volume', why='no sky box could be measured: the template\'s 4096-unit sun volume stays; '
                                                                       'outside it there is no sun shadow or sun lighting: resize it in Radiant to cover the map'))
    # (2026-12-14, the user on flicker: "split by what's an occluder") TEST switch: Umbra's own settings as Treyarch sets them on its maps
    # (mp_combine / mp_sector: umbraSmallestHole 7, umbraSmallestOccluder 48, umbraTileSize 1). The ZM template carries 16 / 96 / 2: any gap
    # under 16 units (blinds, railings, boards) is a solid wall to Umbra and what is behind it vanishes (Nuketown). install.ps1 writes them over
    # the template's values only. Card: Advanced options > Lights and sky > "Umbra settings".
    if maps and not gallery_only and (os.environ.get('CWBO3_UMBRA_TREYARCH') or '').strip().lower() in ('1', 'on', 'yes', 'true'):
        maps[0]['umbra'] = dict(umbraSmallestHole='7', umbraSmallestOccluder='48', umbraTileSize='1')
        say('Umbra (TEST): the map gets Treyarch\'s Umbra settings (smallest hole 7, smallest occluder 48, tile size 1) when it is installed')
    # (2026-12-07, mp_kgb: the minimap was turned 90 degrees) Cold War's worldspawn "northyaw" (KGB 90): BO3's compass.gsc turns the minimap
    # by the compiled map's north, and the template's worldspawn has no northyaw. install.ps1 writes it into the worldspawn.
    if maps and not gallery_only:
        try:
            for e in json.loads((Path(cache) / 'source' / 'entities_offline.json').read_text(encoding='utf8')).get('entities') or []:
                k = e.get('keys') or {}
                if k.get('classname') == 'worldspawn' and str(k.get('northyaw', '')).strip():
                    maps[0]['northyaw'] = str(k['northyaw']).strip()
                    break
        except (OSError, ValueError):
            pass
        if not maps[0].get('northyaw') and kind == 'mp':
            say('!! minimap: Cold War\'s north (worldspawn northyaw) was not found: the map keeps BO3\'s default north; if the minimap is turned, set worldspawn "northyaw" in Radiant')
    if maps and not gallery_only:
        # (2026-12-09, the user: "how is the map ent limit handled ... add it") ONE count of every game entity the map places (template + every
        # prefab), against Black Ops 3's 1,024 (entity_budget.py); the named script models get a prefab of their own first (easy to delete)
        try:
            from . import entity_budget, bo3find
            master_ = final / 'bo3' / 'map_source' / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
            if master_.is_file():
                entity_budget.split_script_models(master_, name, say)
            eb = entity_budget.budget(final, name, kind, bo3find.game_folder(), template)
            eb_lines = entity_budget.report_lines(eb, name)
            for line in eb_lines:
                say(line)
            (final / 'report' / 'game_entities.txt').write_text('\n'.join(eb_lines) + '\n', encoding='utf8')
            maps[0]['game_entities'] = eb['total']
            if entity_budget.too_many(eb):
                not_yet.insert(0, dict(what='%d GAME ENTITIES (Black Ops 3 has %d; %d are kept free for the game)' % (eb['total'], entity_budget.LIMIT, entity_budget.HEADROOM),
                                       why='the map may stop with "G_Spawn: no free entities": report\\game_entities.txt lists every prefab with its count; delete the biggest in Radiant'))
        except Exception as e:          # noqa: BLE001 - said; the map is made without the count
            say('!! the game entities were NOT counted: %s: %s' % (type(e).__name__, e))
            not_yet.append(dict(what='the game entity count', why='the step stopped: %s: %s' % (type(e).__name__, e)))
    # (2026-12-10, a user's Radiant: "Failed to open file 'cw_decal_reveal.techsetdef'") the LAST look at the custom material types: the
    # sorting step gives reveal decals Cold War's soft reveal (cw_decal_reveal types) AFTER the check above copied the types, so a package
    # used them without bringing them (Satellite: 48 materials). Copied again now that every step has set its materials; still missing: said.
    try:
        sd = final / 'bo3' / 'source_data'
        package.place_techsets(final / 'bo3', [g.read_text(encoding='utf8', errors='replace') for g in sorted(sd.rglob('*.gdt'))] if sd.is_dir() else [])
        types2 = package.material_types(final / 'bo3')
        _lines2, missing2 = package.write_types_note(final, types2)
        late = sorted({x['type'] for x in types2['shipped']} - {x['type'] for x in types['shipped']})
        if late:
            say('custom material types the last steps gave materials, now brought by the package too: %s' % ', '.join(late))
        new_missing = sorted(set(missing2) - set(types_missing))
        if new_missing:
            say('!! material types that are not part of Black Ops 3 and not in this package: %s (custom_material_types.txt says how to bring them)' % ', '.join(new_missing))
            not_yet.insert(0, dict(what='%d custom material types the package uses but does not bring: %s' % (len(new_missing), ', '.join(new_missing)),
                                   why='on a PC that does not already have them, materials of these types do not work: see custom_material_types.txt'))
    except Exception as e:          # noqa: BLE001 - said
        say('!! the custom material types were not checked again at the end (%s: %s)' % (type(e).__name__, e))
    # (2026-12-10, "the current package wins") which Cold War map and which export this package is: install.bat compares them with the
    # marker an earlier install left in usermaps\<name> (same map -> update it; another map under the same name -> ask for a new name)
    try:
        cw_map_id = json.loads((Path(cache) / 'manifest.json').read_text(encoding='utf8')).get('map_hash') or ''
    except (OSError, ValueError):
        cw_map_id = ''
    if not cw_map_id:
        mh = re.search(r'map_([0-9a-f]{8})', str(cache).lower())
        cw_map_id = mh.group(1) if mh else ''
    (final / 'map.json').write_text(json.dumps(dict(schema='cw-bo3-map-v2', cw_map_id=cw_map_id, exported=time.strftime('%Y%m%d_%H%M%S'), maps=maps, placements=dict(written=placed, missing=missing, models_missing=len(left)), parts_not_made=failed_parts), indent=1), encoding='utf8')
    report = dict(map=name, made=time.strftime('%Y-%m-%d %H:%M'), parts=done, placements_written=placed, placements_missing=missing, placements_of_the_cold_war_map=total,
                  parts_not_made=failed_parts, placements_hidden_in_the_viewer=n_hidden, models_hidden_in_the_viewer=sorted(hidden_count), missing_models=missing_rows, models_from_the_running_game=len(bo3_models) - len(filled) - len(same_case), models_by_another_letter_case=same_case,
                  models_from_earlier_exported_sets=sorted(n for n in filled if n not in exported_now), models_exported_offline_for_this_map=exported_now,
                  prefabs_at_origin=prefabs, files=files, collision=collision_info,
                  material_types=dict(stock=len(types['stock']), brought_by_the_package=[x['type'] for x in types['shipped']], not_in_the_package=types_missing),
                  experimental=dict(asked=exp_kinds, made=exp_made), seconds=round(time.time() - t0), seconds_by_part={q: (None if v is None else round(v)) for q, v in part_secs.items()},
                  seconds_putting_the_package_together=round(time.time() - t0 - sum(v or 0 for v in part_secs.values())), not_exportable_yet=not_yet)
    (final / 'report' / 'map_report.json').write_text(fix(package.scrub(json.dumps(report, indent=1))), encoding='utf8')
    (final / 'install.bat').write_text(package.INSTALL_BAT, encoding='utf8', newline='')
    (final / 'uninstall.bat').write_text(package.UNINSTALL_BAT, encoding='utf8', newline='')
    (final / 'install.ps1').write_text(package.INSTALL_PS1, encoding='utf8')
    shutil.copy2(Path(package.__file__).with_name('material_conflicts.py'), final / 'material_conflicts.py')          # run by install.ps1 at the end
    shutil.copy2(Path(package.__file__).with_name('bo3_limits.py'), final / 'bo3_limits.py')          # run by install.ps1 BEFORE it copies (2026-12-07)
    (final / 'fix_materials.bat').write_bytes(package.FIX_MATERIALS_BAT.encode('ascii'))          # the same check, any time after a port
    package.write_world_inject(final)          # (2026-12-14) inject_world.bat: after Compile + Light, the world as world surfaces (no flicker); then Link
    collision_note = '' if not collision_info else (
        'COLLISION: this package also has the Cold War map\'s world collision (%s triangles). It is injected into the COMPILED map, not shown in Radiant:\n'
        'compile, light and link the map once in the Launcher, then double-click inject_collision.bat. Everything about it is in COLLISION READ ME.txt.\n\n' % collision_info['triangles'])
    (final / 'READ ME.txt').write_text(fix(('' if not (left or failed_parts) else '!! ' + headline + '\n\n') + collision_note + README.format(
        name=maps[0]['name'] if maps else name, kind=kind, template=template, date=report['made'],
        template_note=" (the game's own)" if template == _tpl.DEFAULT.get(kind) else ' (from a template pack; a Black Ops III folder without it gets "%s" instead)' % _tpl.DEFAULT.get(kind, 'Mod Level'),
        inside=(', '.join(p for p in parts if done.get(p)) or 'nothing') + ''.join('; map %s = %s' % (m['name'], m['what']) for m in maps), placements=placed,
        prefabs=', '.join(Path(p).name for p in prefabs) or 'nothing', not_yet=''.join('  - %s: %s\n' % (x['what'], x['why']) for x in not_yet))), encoding='utf8')
    try:          # (2026-12-06) the terrain's height grids, kept for the terrain injector (route B, REVIEW - Terrain.md): the working files go below
        tsrc = work / 'terrain' / '_work'
        # opt-in (2026-12-06): the injector is a test on the author's PC; other users' packages stay 40 MB lighter without these grids
        wanted = os.environ.get('CWBO3_TERRAIN_INJECT_INPUTS', '').strip() == '1'
        keep = sorted(p for p in tsrc.glob('terrain*') if p.suffix in ('.json', '.npy')) if (wanted and tsrc.is_dir()) else []
        if keep:
            tdst = final / 'terrain_inject'
            tdst.mkdir(parents=True, exist_ok=True)
            for p in keep:
                shutil.copy2(p, tdst / p.name)
            grids = sorted(p.name for p in keep if p.suffix == '.json')
            (tdst / 'READ ME.txt').write_text('\r\n'.join([
                'Cold War\'s terrain height grids of this map (every sample, read from the game at this export): %s, each with its _heights.npy and _slots.npy.' % ', '.join(grids),
                'They are the input of the terrain injector test (2026-12-06): the terrain drawn into the COMPILED map (.d3dbsp), after the compile and',
                'before Light / Link, like the collision injector. It is a test: what the linker does with it is not known yet. Nothing here is installed',
                'by install.bat. The steps are in the review notes, REVIEW - Terrain.md, "Route B" (the injector: research\\terrain_inject_20261206).', '']), encoding='utf8')
            say('terrain injection inputs kept in the package: terrain_inject (%d grids, %.0f MB) - only for the terrain injector test' % (
                len(grids), sum(p.stat().st_size for p in keep) / 2 ** 20))
    except Exception as e:          # noqa: BLE001 - said; the export is complete without them
        say('!! the terrain height grids were not kept for the injector (%s: %s): set CWBO3_KEEP_WORK=1 and export again to keep them' % (type(e).__name__, e))
    try:          # (2026-12-20) Cold War's surface type on every material: without one the linker stops (surface_types.py)
        from . import surface_types
        surface_types.complete(final, say)
    except Exception as e:          # noqa: BLE001 - said; bo3_limits.py G3 writes <none> at install
        say('!! SURFACE TYPES NOT WRITTEN (%s: %s): install.bat writes <none> on them (bullet hits use the default effect)' % (type(e).__name__, e))
    try:          # the package top keeps only READ ME, install.bat, inject_collision.bat and the folders (tidy.py)
        from . import tidy
        tidy.apply(final, say)
    except Exception as e:          # noqa: BLE001 - said; the package works unsorted
        say('!! the package folder was not sorted (%s: %s): its files stay at the top, where the installer also finds them' % (type(e).__name__, e))
    try:          # every file and folder of the package, what it is, what to do with it
        from . import contents
        contents.write(final, say)
    except Exception as e:          # noqa: BLE001 - said; the package is complete without the list
        say('!! WHAT IS IN THIS PACKAGE.txt was not written: %s: %s' % (type(e).__name__, e))
    # (2026-12-07, mp_icbm's link stopped at snd_convert; the user: "how can we ensure that never happens") the limits of Black Ops III's tools,
    # checked on what was just written (bo3_limits.py: the same check install.ps1 runs before it copies)
    try:
        from . import bo3_limits
        lim = bo3_limits.check_package(final)
        if lim:
            bo3_limits.report(lim, say)
            not_yet.insert(0, dict(what='%d things that would stop or spoil the link' % len(lim), why='; '.join('%s %s' % (p['rule'], p['text']) for p in lim[:6])))
        else:
            say('Black Ops III tool limits: nothing in this package breaks a link (sound aliases, zone order)')
    except Exception as e:          # noqa: BLE001 - said; install.ps1 checks again
        say('!! the Black Ops III tool limits were NOT checked: %s: %s' % (type(e).__name__, e))
    # (2026-12-09, the user: "the package ... should also function as a standalone hand off ... so I can send it to anyone") everything the
    # package's GDTs name must be inside it (selfcontained.py); never stops the export, it says so
    try:
        from . import selfcontained
        sc_code, sc = selfcontained.check(final, None, say=say)
        if sc_code == 1:
            not_yet.insert(0, dict(what='STANDALONE hand-off: %d names / %d files the package uses are not inside it' % (
                sc.get('defined_only_by_other_ports_here', 0), len(sc.get('files_missing_own', []))),
                why='defined only by another port installed on this PC: a receiver would get missing pictures / materials (cw_bo3.py selfcontained lists them)'))
    except Exception as e:          # noqa: BLE001 - said; the package is complete without the check
        say('!! the package was NOT checked as a standalone hand-off: %s: %s' % (type(e).__name__, e))
    bad = package.absolute_paths(final) if hasattr(package, 'absolute_paths') else []
    for f, hit in (bad or [])[:5]:
        say('   absolute path left in %s: %s' % (f, hit))
    say('map %s: %s -> %s' % (name, ', '.join('%s %s' % (p, 'ok' if done.get(p) else 'none on this map' if p in none_on_map else 'NOT made') for p in parts), final))
    try:          # (2026-12-09, the user: "logs used to say the amount of gigs it took!") the package's size, per top folder of bo3
        sizes = {}
        for f in final.rglob('*'):
            if f.is_file():
                rel = f.relative_to(final).parts
                key = rel[1] if len(rel) > 2 and rel[0] == 'bo3' else rel[0]
                sizes[key] = sizes.get(key, 0) + f.stat().st_size
        say('package size: %.1f GB (%s)' % (sum(sizes.values()) / 1024 ** 3, ', '.join('%s %.1f GB' % (k, v / 1024 ** 3) for k, v in sorted(
            sizes.items(), key=lambda kv: -kv[1])[:6] if v >= 0.05 * 1024 ** 3)))
    except OSError as e:
        say('package size: not measured (%s)' % e)
    say('%d model placements and %d prefabs at the origin; install.bat asks where Black Ops III is and creates from the "%s" template: %s' % (
        placed, len(prefabs), template, ', '.join('%s (%s)' % (m['name'], m['what']) for m in maps) or 'no map'))
    say('NOT EXPORTABLE YET (%d, listed in report/map_report.json and READ ME.txt):' % len(not_yet))
    for x in not_yet[:14]:
        say('   %s: %s' % (x['what'], str(x['why'])[:150]))
    code = 0 if all(done.get(p) or p in none_on_map for p in parts) and not left and not failed_parts else 2          # 2 = a package was made, with something missing
    whole = not gallery_only and set(parts) == set(PARTS)
    # Nothing left to continue (every part made, or not there on this map like a missing terrain grid): the working files go. A part that
    # was NOT made keeps them, so the export can be continued. What a later run must know (this_map_has_no_terrain_grid.txt) stays.
    finished = whole and not failed_parts and not os.environ.get('CWBO3_KEEP_WORK')
    if work_away:          # the working files are not in the export folder: say where, and take them away when nothing more is to come
        if finished:
            # (2026-12-09, the user: "logs used to say the amount of gigs it took!") measured before they go
            try:
                work_gb = sum(f.stat().st_size for f in work.rglob('*') if f.is_file()) / 1024 ** 3
            except OSError:
                work_gb = None
            shutil.rmtree(work, ignore_errors=True)
            try:
                (out / 'parts' / POINTER).unlink()
            except OSError:
                pass
            if work.parent.name in ('_cwwork', 'cwbo3'):
                try:
                    work.parent.rmdir()          # the shared short folder, when no other export is using it
                except OSError:
                    pass
            say('The working files were removed (%s%s).' % ('%.1f GB freed in ' % work_gb if work_gb is not None else '', work))
        else:
            size = sum(f.stat().st_size for f in work.rglob('*') if f.is_file()) / 1024 ** 3
            say('The working files are kept so the export can be continued: %.1f GB in %s (delete that folder when you do not want to continue).' % (size, work))
    elif finished and work.is_dir():          # inside the export folder: the part folders go, the notes stay (the package holds hard links of what it needs)
        freed = 0
        for d in [p for p in work.iterdir() if p.is_dir()]:
            freed += sum(s.st_size for s in (f.stat() for f in d.rglob('*') if f.is_file()) if s.st_nlink <= 1)          # a hard link the package keeps frees nothing
            shutil.rmtree(d, ignore_errors=True)
        say('The working files were removed (%.1f GB freed in %s; the package keeps everything it needs).' % (freed / 1024 ** 3, work))
    elif work.is_dir():
        say('The working files are kept in %s so the export can be continued (a part was not made).' % work)
    steps.end()
    spent = sum(v or 0 for v in part_secs.values())
    say('TIME: ' + ', '.join('%s %s' % (q, 'already made' if part_secs.get(q) is None else clock(part_secs[q])) for q in parts if q in part_secs)
        + '; putting the package together %s; %s in all for this run' % (clock(time.time() - t0 - spent), clock(time.time() - t0)))
    if not gallery_only:
        say(headline)          # the last word: every placement is in the map, or how many are not (never buried in a list)
    return code
