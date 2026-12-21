"""Export the map that is loaded in Cold War to Black Ops 3: one command, started by the Cold War card on Greyhound's Map export page.

    mapkit.py export-bo3 [--kind map|gallery] [--name NAME]

What it decides by itself, and says:
  the map       the one loaded in the running game
  the name      what was typed in Greyhound, else <mp or zm>_<the map's own number> (for example mp_1139c7bf)
  to continue   when an export of this map did not finish, it is continued (its finished parts are kept, its name is kept)
  placements    when the map was never opened in the Map Kit, the placed models are listed first (quick)
The window shows every step; the last lines say whether the map is complete and where the package with install.bat is.
Nothing is put into Black Ops III by this command: install.bat in the package does that, when you run it.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import export as mexport
from . import pipeline
from .cache import MapCache
from .common import CACHE_ROOT, EXPORT_ROOT, GREYHOUND, HOME_SOURCE
from .offline import Tee, greyhound_settings
from .offline import console as _console

HERE = Path(__file__).resolve().parent.parent
_SUPPORT = dict(logs=[])          # (2026-12-09) the log files of this run, newest-named first: the crash banner says which one to send
PARTS = ('models', 'world', 'splines', 'terrain')
NAME = re.compile(r'(zm|mp)_[a-z0-9_]{1,24}')
# (2026-12-09) the export card's Advanced options: short names the card writes, and the switch each one sets
ADVANCED_ALIASES = {'ENTS': 'CWBO3_ENTITY_TYPES', 'LIFT': 'CWBO3_TERRAIN_LIFT', 'LIFTFADE': 'CWBO3_TERRAIN_LIFT_FADE', 'LIFTCAP': 'CWBO3_TERRAIN_LIFT_CAP'}


def advanced_switches(exper):
    """the card's Advanced options in the Extras list ('ents=triggers+volumes', 'lift=depth', 'cwbo3_x=v') -> [(SWITCH, value)]; anything that is
    not a CWBO3_ / CW_ switch with a plain value is left out and said"""
    out = []
    for tok in [x.strip() for x in str(exper or '').replace(';', ',').split(',') if '=' in x]:
        k, v = [s.strip() for s in tok.split('=', 1)]
        if k.lower() == 'parts':          # the card's Parts row: passed as --parts (chosen_parts), not a switch
            continue
        ku = ADVANCED_ALIASES.get(k.upper(), k.upper())
        v = v.replace('+', ',') if ku == 'CWBO3_ENTITY_TYPES' else v.replace('+', ' ') if ku == 'CWBO3_TERRAIN_LIFT_FADE' else v
        if not re.fullmatch(r'(CWBO3|CW)_[A-Z0-9_]{1,60}', ku) or not re.fullmatch(r'[A-Za-z0-9_.,\- ]{0,200}', v):
            print('!! advanced option IGNORED (not a CWBO3_ / CW_ switch with a plain value): %s' % tok)
            continue
        out.append((ku, v))
    return out


def chosen_parts(exper):
    """(2026-12-09) the card's Parts row ('parts=models+world+splines' in the Extras list) -> the parts to export, or None = all four"""
    for tok in [x.strip() for x in str(exper or '').replace(';', ',').split(',') if '=' in x]:
        k, v = [s.strip() for s in tok.split('=', 1)]
        if k.lower() == 'parts':
            sel = [p for p in PARTS if p in v.lower().replace('+', ',').split(',')]
            return sel if sel and len(sel) < len(PARTS) else None
    return None


def zone_of(map_hash):
    """the Cold War map code name of a map id (hash63 of maps/<mode>/<zone>.d3dbsp) from cw_zones.txt shipped with the Map Kit, or None"""
    try:
        from .offline import hash63
        want = int(str(map_hash), 16) & 0x7fffffffffffffff
        zones = [x.strip() for x in (HERE / 'cw_zones.txt').read_text(encoding='utf8').splitlines() if x.strip() and not x.startswith('#')]
    except (OSError, ValueError):
        return None
    return next((z for z in zones for k in ('mp', 'zm', 'cp', 'wz') if hash63('maps/%s/%s.d3dbsp' % (k, z)) == want), None)


def default_name(map_hash, label):
    """<mp or zm>_<the map's label, spaces as _> (for example mp_map_1139c7bf): zm when the label says it is a Zombies map"""
    if not label or re.fullmatch(r'map [0-9a-f]{8}', label.strip().lower()):
        label = zone_of(map_hash) or label          # (2026-12-10) the real name (mp_nuketown6) from the list shipped with the Map Kit
    low = (label or '').lower()
    body = re.sub(r'[^a-z0-9]+', '_', re.sub(r'^(zm|mp)[_ ]', '', low)).strip('_') or map_hash[:8].lower()
    return (('zm_' if low.startswith('zm') or '_zm_' in low else 'mp_') + body)[:27].rstrip('_')


def work_of(folder):
    """where an export folder keeps its working files (it may have put them on a faster disk and left a note)"""
    ptr = folder / 'parts' / 'working_files_are_here.txt'
    try:
        there = Path(ptr.read_text(encoding='utf8').strip()) if ptr.is_file() else None
    except OSError:
        there = None
    return there if there is not None and there.is_dir() else folder / 'parts'


def parts_made(folder):
    """{part: map name} for the parts of a whole-map export that are finished"""
    out = {}
    work = work_of(folder)
    for part in PARTS:
        for d in (work / part).glob('*_%s_bo3_package' % part) if (work / part).is_dir() else []:
            if d.is_dir():
                out[part] = d.name[:-len('_%s_bo3_package' % part)]
    return out


def resume_folder(given):
    """the export folder a user pointed at (the folder itself, its parts folder, or its package folder) -> the export folder, or None"""
    for d in (given, given.parent, given.parent.parent):
        if d.name.endswith('_bo3_map') and (d / 'parts').is_dir():
            return d
    return None


def has_package(folder):
    return any((x / 'install.bat').is_file() for x in Path(folder).glob('*_bo3_package'))


def export_map_id(folder):
    """the map an export folder was STARTED on: the cache its first run was given (first line of its export_log.txt), else its job.json.
    (A later run never changes it: on 2026-11-26 a resume started while the game sat in the lobby wrote the lobby's id into job.json.)"""
    import re
    try:
        with open(Path(folder) / 'export_log.txt', encoding='utf8', errors='replace') as f:
            for line in f:
                if line.startswith('---- '):
                    m = re.search(r'[\\/](cw_[0-9a-f]{16})(?:\s|$)', line)
                    if m:
                        return m.group(1)
                    break
    except OSError:
        pass
    try:
        return json.loads((Path(folder) / 'job.json').read_text(encoding='utf8')).get('map_id')
    except (OSError, ValueError):
        return None


def resume_without_game(given):
    """the export to resume when the game is not running: the folder the user gave, else the newest export without a finished package
    -> (folder, map id from its job.json) or None"""
    cands = []
    if given:
        f = resume_folder(Path(given))
        cands = [f] if f is not None else []
    else:          # (2026-12-17) every place exports go: Greyhound's own folder AND the card's Output destination (export_roots)
        cands = sorted((x for r in export_roots() for x in r.glob('*/*_bo3_map') if x.is_dir() and parts_made(x) and not has_package(x)),
                       key=lambda x: x.name, reverse=True)[:1]
    for f in cands:
        mid = export_map_id(f)
        if mid:
            return f, mid
    return None


def unfinished(label, map_id):
    """the newest whole-map export of this map that has some but not all of its parts -> (folder, map name, parts made) or None.
    (2026-12-17, the user: "shouldnt resume from be tied to your exports??") looked for in every place exports go (export_roots: Greyhound's own
    folder and the card's Output destination), as "Your exports" lists them; before, only Greyhound's own folder, so an export to the chosen
    destination was never found to resume. An export is this map's when it says so itself (export_map_id: the map it was started on), not by
    the name of the folder above it (that came from the map's label at the time, which can change). Folder names start with their date
    and time: the newest is the newest of all of them."""
    found = [x for r in export_roots() for x in r.glob('*/*_bo3_map') if x.is_dir() and export_map_id(x) == map_id]
    for d in sorted(found, key=lambda x: x.name, reverse=True):
        made = parts_made(d)
        if made and (len(made) < len(PARTS) or not has_package(d)):          # parts missing, or the final package was never finished
            return d, sorted(set(made.values()))[0], made
        if made:
            return None          # the newest one is whole: a new export starts
    return None


def plan(map_id, label, map_hash, dest=None):
    """what an export of this map would do, before it starts: where it goes, the name it gets, the unfinished export that can be resumed"""
    root = (Path(dest) if dest else EXPORT_ROOT) / mexport._safe(label or map_id)
    out = dict(destination=str(root), default_name=default_name(map_hash, label), unfinished=None)
    old = unfinished(label, map_id)
    if old is not None:
        out['unfinished'] = dict(folder=str(old[0]), name=old[1], parts_made=[q for q in PARTS if q in old[2]], parts_left=[q for q in PARTS if q not in old[2]])
    return out


def export_roots():
    """where exports are: Greyhound's own export folder and the Output destination chosen on the card (cwbo3dest), each once.
    (2026-12-10, a user's "Your exports" said "None yet." although the export was complete: it looked only in the first.)"""
    roots = [EXPORT_ROOT]
    try:
        dest = (greyhound_settings().get('cwbo3dest') or '').strip().strip('"')
    except Exception:          # noqa: BLE001 - the list still shows Greyhound's own folder
        dest = ''
    if dest:
        roots.append(Path(dest))
    out, seen = [], set()
    for r in roots:
        try:
            k = str(r.resolve()).lower()
        except OSError:
            continue
        if k not in seen and r.is_dir():
            seen.add(k)
            out.append(r)
    return out


def map_caches(pkg):
    """the map data (cache) folders that may belong to a package: its export's job.json map id (or the map_<8 hex> folder name), looked
    for in the Map Kit's cache folder and in the cache folder beside the export folder it sits in (an export made by another Greyhound)"""
    pkg = Path(pkg)
    mid, roots = '', [CACHE_ROOT]
    for d in pkg.parents:
        if not mid and (d / 'job.json').is_file():
            try:
                mid = (export_map_id(d) or json.loads((d / 'job.json').read_text(encoding='utf8')).get('map_id') or '')[3:11]
            except (OSError, ValueError, TypeError):
                pass
        if d.name.lower().startswith('map_') and len(d.name) == 12:
            mid = mid or d.name[4:]
            roots.append(d.parent.parent / 'cache')          # <map_kit>\exports\map_<id>\<export> -> <map_kit>\cache
    if not mid:
        return []
    out = []
    for r in roots:
        for c in sorted(r.glob('cw_%s*' % mid)) if r.is_dir() else []:
            if (c / 'source' / 'instances.json').is_file() and c not in out:
                out.append(c)
    return out


def exports_list(this_label=None):
    """every Black Ops 3 export made so far, newest first: [{map, name, kind, state, parts_made, parts_left, folder, package, this_map}]"""
    out = []
    here = mexport._safe(this_label) if this_label else None
    for d in sorted((x for r in export_roots() for x in r.glob('*/*_bo3_*') if x.is_dir()), key=lambda x: x.name, reverse=True):
        kind = d.name.rsplit('_bo3_', 1)[-1]
        if kind not in ('map', 'gallery', 'fxgallery'):
            continue
        made = parts_made(d)
        pkgs = [x for x in d.glob('*_bo3_package') if (x / 'install.bat').is_file()]
        if not made and pkgs:
            # (2026-12-10, the user: "why is my Your exports empty??") the parts live in the working folder, which a complete export deletes: a
            # finished package then looked "not started" (no Install / Add clutter buttons). Its own report says what was made.
            for x in pkgs:
                try:
                    rep = json.loads((x / 'report' / 'map_report.json').read_text(encoding='utf8'))
                except (OSError, ValueError):
                    continue
                made = {q: rep.get('map') or x.name[:-len('_bo3_package')] for q, ok in (rep.get('parts') or {}).items() if ok and q in PARTS}
                made.update({q: rep.get('map') or '' for q in PARTS if q not in made and q not in (rep.get('parts_not_made') or [])
                             and q not in (rep.get('parts') or {})})          # a part this map has none of (no terrain grid ...) is not missing
                if made:
                    break
        try:
            name = json.loads((d / 'job.json').read_text(encoding='utf8')).get('name') or ''
        except (OSError, ValueError):
            name = ''
        name = name or (sorted(set(made.values()))[0] if made else (pkgs[0].name[:-len('_bo3_package')] if pkgs else ''))
        if not name:
            continue
        if kind in ('gallery', 'fxgallery'):
            state = 'done' if pkgs else 'not finished'
            left = []
        else:
            left = [q for q in PARTS if q not in made]
            state = 'done' if not left and pkgs else ('partly done' if made else 'not started')
        pkgs.sort(key=lambda x: (x.name != name + '_bo3_package', x.name))          # the export's own package first, copies after it
        out.append(dict(map=d.parent.name, name=name, kind=kind, state=state, parts_made=[q for q in PARTS if q in made], parts_left=left, folder=str(d),
                        package=str(pkgs[0]) if pkgs else '', this_map=d.parent.name == here, installed=installed_state(pkgs[0]) if pkgs else 'no package'))
        for x in pkgs[1:]:          # (2026-12-10) copies beside it under another name ("Make a ZM copy", cw_bo3.py rename): a row each, installable
            whole = (x / 'installer' / 'map.json').is_file() or (x / 'map.json').is_file()          # a copy that was stopped half way is not installable
            out.append(dict(map=d.parent.name, name=x.name[:-len('_bo3_package')], kind=kind, state='done' if whole else 'not finished', parts_made=[q for q in PARTS if q in made],
                            parts_left=[], folder=str(d), package=str(x), this_map=d.parent.name == here, installed=installed_state(x), copy_of=name))
    # (2026-12-10, the Repair button; Hybs: his zm_nuked package is in his OLD Greyhound folder) packages installed on this PC from anywhere else
    # (another Greyhound folder, a package someone sent): this PC's list of installed packages. Only ones that still exist and are installed.
    seen = {str(Path(e['package'])).lower() for e in out if e.get('package')}
    for x in installed_elsewhere():
        if str(x).lower() in seen:
            continue
        seen.add(str(x).lower())
        name = x.name[:-len('_bo3_package')] if x.name.endswith('_bo3_package') else x.name
        out.append(dict(map=x.parent.parent.name if x.parent.parent.name.startswith('map_') else '', name=name, kind='map', state='done',
                        parts_made=[], parts_left=[], folder=str(x.parent), package=str(x), this_map=False, installed=installed_state(x),
                        elsewhere=True))
    # (2026-12-21) package gone: Inject world still works from Black Ops III. Only an INSTALLED row of the same name covers it (review: a stale
    # "Not installed" export of that name hid the installed map, and no row offered Inject world)
    out += installed_without_package(e['name'] for e in out if e.get('installed') in ('installed', 'partly installed'))
    # (2026-12-21) and the ones installed INTO a map of the user's own, package gone (the map's .map names the Cold War prefab)
    covered = set()
    for e in out:
        if e.get('package') and e.get('installed') in ('installed', 'partly installed'):
            try:
                t = (Path(e['package']) / 'installer' / 'install_into_map.txt').read_text(encoding='utf-8-sig').strip().splitlines()
                covered.add('%s@%s' % (e['name'].lower(), t[0].strip().lower()))
            except (OSError, IndexError):
                pass
    out += installed_into_your_maps(covered)
    # (2026-12-14, the user: "add inject collision there too") which packages carry Cold War's collision (inject_collision.bat): the card's
    # More menu offers Inject collision only for those
    for e in out:
        e['collision'] = bool(e.get('package')) and (Path(e['package']) / 'inject_collision.bat').is_file()
    return out


def installed_elsewhere():
    """package folders in this PC's list of installed packages (%LOCALAPPDATA%\\cw_bo3_package\\installed_packages.txt) that still exist, are
    map packages (install.bat + map.json) and are installed (not "not installed")"""
    reg = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'cw_bo3_package' / 'installed_packages.txt'
    out = []
    try:
        lines = reg.read_text(encoding='utf-8-sig').splitlines() if reg.is_file() else []
    except OSError:
        lines = []
    for ln in lines:
        x = Path(ln.strip().strip('"')) if ln.strip() else None
        try:
            if x is None or not (x / 'install.bat').is_file() or not ((x / 'installer' / 'map.json').is_file() or (x / 'map.json').is_file()):
                continue
            if installed_state(x) == 'not installed':
                continue
        except OSError:
            continue
        out.append(x)
    return out


_BO3_SAID = []


def bo3_folder():
    """(2026-12-21) ONE answer for both plug-ins: the materials plug-in's cwbo3.templates.bo3_folder (the folder chosen in Greyhound, else the
    one the package installer used last on this PC, else the usual search). Without that plug-in: Greyhound's choice, else the installer's."""
    try:
        T = _templates_module()
    except Exception as e:          # noqa: BLE001 - the plug-in's code did not load: said once; the two places this plug-in can read itself
        T = None
        if not _BO3_SAID:
            _BO3_SAID.append(1)
            print('!! the Black Ops III folder is looked up without the materials plug-in\'s rules: its cwbo3.templates did not load (%s: %s)' % (
                type(e).__name__, e), file=sys.stderr, flush=True)
    if T is not None:
        return T.bo3_folder()
    return _greyhound_bo3() or _installer_bo3()


def _installer_bo3():
    """the Black Ops III folder the package installer used last on this PC (it remembers it), or None"""
    f = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'bo3_folder.txt'
    try:
        p = Path(f.read_text(encoding='utf-8-sig', errors='replace').strip())
    except OSError:
        return None
    return p if p.is_dir() else None


def _greyhound_bo3():
    """the Black Ops III folder chosen in Greyhound (Settings > Output), or None"""
    try:
        v = (greyhound_settings().get('bo3root') or '').strip().strip('"')
    except Exception:          # noqa: BLE001
        return None
    return Path(v) if v and (Path(v) / 'share').is_dir() else None


def restore_tools_shader(bo3, say=print):
    """(2026-12-10, a user's Radiant: "ERROR: Couldn't read shader 'toolsgfx\\debug_texeldensity.hlsl'") the mod tools' own COMPILED copy of that
    shader (Treyarch never shipped its source; every material's debug view names it). The plug-in carries the stock files (bo3_fixes): the
    missing ones are copied in, none is overwritten. -> how many were put back"""
    plug = mexport.bo3_plugin()
    rel = Path('share/assetconvert/ToolsGfx/shaders_modtools/v14/f8/debug_texeldensity.hlsl')
    src = (plug.parent / 'bo3_fixes' / rel) if plug is not None else None
    if bo3 is None or src is None or not src.is_dir():
        return 0
    dst = Path(bo3) / rel
    n = 0
    try:
        for f in src.iterdir():
            if f.is_file() and not (dst / f.name).exists():
                dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst / f.name)
                n += 1
    except OSError as e:
        say('!! could not put back Radiant\'s compiled debug shader (%s): Radiant may say "Couldn\'t read shader toolsgfx\\debug_texeldensity.hlsl" (harmless)' % e)
        return n
    if n:
        say('Radiant fix: %d missing files of the mod tools\' compiled debug shader put back (%s): no more "Couldn\'t read shader toolsgfx\\debug_texeldensity.hlsl"' % (n, dst))
    return n


def this_greyhound():
    """(2026-12-10, a user ran an OLD Greyhound from another folder without knowing) which Greyhound this is: its folder, when its release was
    built (RELEASE-MANIFEST.json), and a fingerprint of the code that matters (changes with every update zip too)"""
    import hashlib
    root = GREYHOUND.parent
    made = ''
    try:
        made = json.loads((root / 'RELEASE-MANIFEST.json').read_text(encoding='utf-8')).get('made') or ''
    except (OSError, ValueError):
        pass
    h = hashlib.sha256()
    plug = mexport.bo3_plugin()
    for f in [root / 'ui' / 'app.js', Path(__file__).resolve(), Path(__file__).resolve().parent / 'common.py'] + (
            [plug.parent / 'cwbo3' / x for x in ('mapexport.py', 'rename.py', 'patch.py', 'package.py')] if plug is not None else []):
        try:
            h.update(f.read_bytes())
        except OSError:
            h.update(b'-')
    return dict(folder=str(root), made=made, code=h.hexdigest()[:8])


def installed_state(pkg):
    """'installed' / 'not installed' / 'partly installed' for the card: the files the installer recorded for this package, are they in the
    Black Ops III folder? (a sample of the record; cheap enough to ask every time the card opens)
    (2026-12-10) the folder THIS package was installed into (its installed_into.txt) first; the one the installer used last otherwise"""
    bo3 = None
    for f in (Path(pkg) / 'installer' / 'installed_into.txt', Path(pkg) / 'installed_into.txt'):
        try:
            q = Path(f.read_text(encoding='utf-8-sig', errors='replace').strip().splitlines()[0].strip()) if f.is_file() else None
        except (OSError, IndexError):
            q = None
        if q is not None and q.is_dir():
            bo3 = q
            break
    bo3 = bo3 or bo3_folder()
    rec = Path(pkg) / 'installer' / 'installed_files.txt'
    rec = rec if rec.is_file() else Path(pkg) / 'installed_files.txt'
    if bo3 is None or not rec.is_file():
        return 'not installed'
    try:
        lines = [x.strip() for x in rec.read_text(encoding='utf-8-sig', errors='replace').splitlines() if x.strip()]
    except OSError:
        return 'not installed'
    if not lines:
        return 'not installed'
    step = max(1, len(lines) // 40)
    sample = lines[::step][:40]
    there = sum(1 for x in sample if not Path(x).is_absolute() and '..' not in Path(x).parts and (bo3 / x).is_file())
    return 'installed' if there == len(sample) else 'not installed' if there == 0 else 'partly installed'


# (2026-12-15, the user: "use that path to support ... targeted updates, repairs, or hotfixes (such as repairing or updating audio) without
# requiring a full re-export") the card's More > Update parts: ONE part of a finished package made again by cw_bo3.py patch (no export), then,
# when the package is installed, the installed map updated from it the way Repair does (refresh-installer + install.bat: shows and asks first).
# Only steps that need no running game (the game-file steps prepare Cold War's files offline by themselves); the card's labels -> patch steps.
UPDATE_PARTS = {
    'sounds': ('sounds',),
    'lights': ('lights',),
    'effects': ('fx_brightness', 'vehicle_lights', 'fx_models'),          # fx_models (2026-12-15): effect-model materials (tumbleweed cut-outs)
    'entities': ('entities',),
    'ropes': ('ropes',),
    'decals': ('volume_decals', 'terrain_decals', 'gloss_range'),          # gloss_range (2026-12-16): decal materials' gloss from Cold War
    'uvs': ('uvs',),
}


def package_action(a):
    """package-bo3: install or uninstall one finished package, in a window of its own that shows what will happen and asks first.
    Which package and what to do: --package / --action, else what the card in Greyhound set (cwbo3pkgfolder, cwbo3pkgaction)."""
    gs = greyhound_settings()
    action = (getattr(a, 'action', None) or gs.get('cwbo3pkgaction') or '').strip().lower()
    given = (getattr(a, 'package', None) or gs.get('cwbo3pkgfolder') or '').strip().strip('"')
    mapname = (getattr(a, 'map', None) or gs.get('cwbo3pkgmap') or '').strip().lower()
    # (2026-12-21 review) --map on the command line wins over a package the card chose earlier (it stays in greyhound.json)
    if action == 'world' and mapname and (not given or (getattr(a, 'map', None) and not getattr(a, 'package', None))):
        into = (getattr(a, 'into', None) if getattr(a, 'map', None) else gs.get('cwbo3pkginto')) or ''
        return inject_world_by_name(mapname, into.strip().lower() or None)
    if not given:
        print('!! no package was chosen (press Install or Uninstall beside an export on the card in Greyhound)')
        return 2
    pkg = Path(given)
    if action not in ('install', 'uninstall', 'clutter', 'zm', 'mp', 'repair', 'world', 'collision', 'update', 'into'):
        print('!! nothing to do: the action is "%s" (install, uninstall, clutter, zm, mp, repair, world, collision, update or into)' % action)
        return 2
    if not (pkg / 'install.bat').is_file():
        print('!! %s is not a Black Ops 3 package (it has no install.bat)' % pkg)
        return 2
    if action == 'install':
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline([str(pkg / 'install.bat')]), pause=False)          # install.bat pauses itself
    if action == 'into':
        # (2026-12-15, the user: "into maps that already exist in my black ops 3 radiant") the package's install.bat with -Into ?: it lists the
        # user's maps in that Black Ops III folder, installs the assets as usual and adds the Cold War map to the chosen one as one prefab (with its
        # scripts, zone lines, sound entry; recorded, uninstall.bat takes out exactly that). install.bat pauses itself.
        # an export made before -Into existed has an installer without it: brought up to this Greyhound first (refresh-installer, as Repair)
        plug = mexport.bo3_plugin()
        if plug is None:
            print(mexport.bo3_missing('installing into your map'))
            return 2
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline([sys.executable, '-u', str(plug), 'refresh-installer', str(pkg)]) + ' && '
                          + subprocess.list2cmdline([str(pkg / 'install.bat'), '-Into', '?']), pause=False)
    if action in ('install', 'into'):
        restore_tools_shader(bo3_folder())
    elif action == 'repair':
        # (2026-12-10, the user: "add repair package option") the installer inside the package is brought up to this Greyhound
        # (cw_bo3.py refresh-installer: nothing else in the package changes), then its install.bat runs in the same window: it UPDATES the
        # installed map, gives it its own copies of what other GDTs define differently, checks every picture and prints one summary.
        plug = mexport.bo3_plugin()
        if plug is None:
            print(mexport.bo3_missing('Repair'))
            return 2
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline([sys.executable, '-u', str(plug), 'refresh-installer', str(pkg)]) + ' && '
                          + subprocess.list2cmdline([str(pkg / 'install.bat')]), pause=False)
        restore_tools_shader(bo3_folder())
    elif action in ('zm', 'mp'):
        # (2026-12-10, the user: "make it for someone else that has this issue" / "can you switch zm to mp") a zombies copy of a multiplayer
        # package or a multiplayer copy of a zombies one, beside it: cw_bo3.py rename (every name inside follows, the template and the script
        # folders become the other kind's). The template: the card's choice when it is of that kind, else the game's ZM / MP Mod Level.
        plug = mexport.bo3_plugin()
        base = pkg.name[:-len('_bo3_package')] if pkg.name.endswith('_bo3_package') else pkg.name
        new = action + '_' + (base[3:] if base.lower().startswith(('mp_', 'zm_')) else base)
        if plug is None or base.lower().startswith(action + '_'):
            print('!! cannot make a %s copy: %s' % (action.upper(), mexport.bo3_missing('the ZM / MP copy')[3:] if plug is None else
                  '%s is a %s map already' % (base, 'zombies' if action == 'zm' else 'multiplayer')))
            return 2
        if (pkg.parent / (new + '_bo3_package')).exists():
            print('!! %s is there already: %s (Install it from the card)' % (new, pkg.parent / (new + '_bo3_package')))
            return 2
        tpl = (gs.get('cwbo3template') or '').strip()
        args = [sys.executable, '-u', str(plug), 'rename', str(pkg), '--name', new] + (['--template', tpl] if tpl.upper().startswith(action.upper()) else [])
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline(args))
    elif action == 'collision':
        # (2026-12-14, the user: "add inject collision there too") the package's own inject_collision.bat (after Compile + Light + Link once;
        # COLLISION READ ME.txt): it asks which map and checks before it writes; it pauses by itself
        if not (pkg / 'inject_collision.bat').is_file():
            print('!! %s has no collision to inject (no inject_collision.bat: it was exported without collision)' % pkg)
            return 2
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline([str(pkg / 'inject_collision.bat')]), pause=False)
    elif action == 'world':
        # (2026-12-14, mp_drive: the world as placed models flickered, drawn as world surfaces it did not) after Compile + Light, the world
        # pieces out of the compiled map and their triangles in as world surfaces (cw_bo3.py inject-world: it brings inject_world.bat into the
        # package first, then shows what it will do and waits for YES); then the user Links
        plug = mexport.bo3_plugin()
        if plug is None:
            print(mexport.bo3_missing('injecting the world'))
            return 2
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline([sys.executable, '-u', str(plug), 'inject-world', str(pkg)]))
    elif action == 'update':
        part = (getattr(a, 'part', None) or gs.get('cwbo3pkgpart') or '').strip().lower()
        plug, caches = mexport.bo3_plugin(), map_caches(pkg)
        if part not in UPDATE_PARTS or plug is None or not caches:
            print('!! cannot update: %s' % ('"%s" is not a part this can update (%s)' % (part, ', '.join(UPDATE_PARTS)) if part not in UPDATE_PARTS else
                  mexport.bo3_missing('Update parts')[3:] if plug is None else
                  'the map data of this export was not found (looked in %s and beside the export folder)' % CACHE_ROOT))
            return 2
        line = subprocess.list2cmdline([sys.executable, '-u', str(plug), 'patch', str(pkg), '--cache', str(caches[-1]), '--steps', ','.join(UPDATE_PARTS[part])])
        installed = (pkg / 'installer' / 'installed_into.txt').is_file()
        if installed:          # the installed map follows the package: the installer brought up to this Greyhound, then install.bat (it asks first, pauses itself)
            line += ' && ' + subprocess.list2cmdline([sys.executable, '-u', str(plug), 'refresh-installer', str(pkg)]) + ' && ' + subprocess.list2cmdline([str(pkg / 'install.bat')])
        from .common import window_line
        cmd = window_line(line, pause=not installed)
    elif action == 'clutter':
        # (2026-12-10, the user: "make it an easy patch before a user installs") Cold War's clutter into this package: the play area is planned
        # again with the clutter, distant foliage gives way (patch.clutter_step). The map's cache: exports\map_<8 hex>\... -> cache\cw_<8 hex>...
        plug = mexport.bo3_plugin()
        caches = map_caches(pkg)
        if plug is None or not caches:
            print('!! cannot add clutter: %s' % (mexport.bo3_missing('adding clutter')[3:] if plug is None else
                  'the map data of this export was not found (looked in %s and beside the export folder)' % CACHE_ROOT))
            return 2
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline([sys.executable, '-u', str(plug), 'patch', str(pkg), '--cache', str(caches[-1]), '--steps', 'clutter']))
    else:
        plug = mexport.bo3_plugin()
        if plug is None:
            print(mexport.bo3_missing('Uninstall'))
            return 2
        from .common import window_line
        cmd = window_line(subprocess.list2cmdline([sys.executable, '-u', str(plug), 'uninstall', str(pkg), '--ask']))
    new_console = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0)
    try:
        subprocess.Popen(cmd, cwd=str(pkg), creationflags=new_console | 0x01000000)          # CREATE_BREAKAWAY_FROM_JOB: outlives Greyhound
    except OSError:
        subprocess.Popen(cmd, cwd=str(pkg), creationflags=new_console)
    print('A window opened: %s' % ('it brings the package\'s installer up to this Greyhound, then runs install.bat: it shows what it will update and asks first' if action == 'repair' else
                                    'it shows what it will inject into the compiled map and asks first (then Link the map)' if action == 'world' else
                                    'it runs the package\'s inject_collision.bat: it asks which map and checks before it writes' if action == 'collision' else
                                    'it asks which of your maps the Cold War map goes into, shows what it will copy and asks first' if action == 'into' else
                                    'it adds the clutter to the package (then press Install)' if action == 'clutter' else
                                    ('it makes that part of the package again, then updates the installed map (install.bat shows what it will update and asks first)' if (pkg / 'installer' / 'installed_into.txt').is_file() else 'it makes that part of the package again (then press Install)') if action == 'update' else
                                    'it makes the %s copy beside this package (then press Install on it)' % ('zombies' if action == 'zm' else 'multiplayer') if action in ('zm', 'mp') else
                                    'it shows what will be %s and asks first.' % ('installed' if action == 'install' else 'taken out')))
    return 0


def inject_world_by_name(name, into=None):
    """(2026-12-21, the user: "Does inject world work if the user deleted their previous greyhound which held their packages?") Inject world
    reads only Black Ops III's own files (the installed world prefab and models, the GDTs, the compiled map), so a map whose package folder is
    gone is injected by its name: cw_bo3.py inject-world --map, in a window that shows what it will do and asks first"""
    for n in [name] + ([into] if into else []):
        if not re.fullmatch(r'[a-z0-9_]{1,63}', n):
            print('!! "%s" is not a map name' % n)
            return 2
    plug = mexport.bo3_plugin()
    if plug is None:
        print(mexport.bo3_missing('injecting the world'))
        return 2
    bo3 = bo3_folder()          # (2026-12-21 review) the folder the list found it in, passed on: never looked up twice
    if bo3 is None:
        print('!! no Black Ops III folder found: choose it in Greyhound\'s settings')
        return 2
    from .common import window_line
    cmd = window_line(subprocess.list2cmdline([sys.executable, '-u', str(plug), 'inject-world', '--map', name, '--bo3', str(bo3)]
                                              + (['--into', into] if into else [])))
    new_console = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0)
    try:
        subprocess.Popen(cmd, cwd=str(Path(plug).parent), creationflags=new_console | 0x01000000)          # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(cmd, cwd=str(Path(plug).parent), creationflags=new_console)
    print('A window opened: it shows what it will inject into the compiled map %s and asks first (then Link the map)' % (into or name))
    return 0


_COLD_WAR_PREFAB = re.compile(rb'"model"\s+"_prefabs[/\\]cold_war[/\\]([^/\\"]+)[/\\]', re.I)


def installed_into_your_maps(covered):
    """(2026-12-21, the user: "Add it first") Cold War maps installed INTO one of the user's own maps ("Install into my map" adds ONE
    misc_prefab "_prefabs/cold_war/<cold war map>/..." at 0 0 0 to map_source\\<mp|zm|cp>\\<map>.map): found by reading those .map files,
    so Inject world works without the package that recorded the choice. covered = "<cold war map>@<your map>" already listed with a package.
    -> rows (name = the Cold War map, into = the user's map)"""
    try:
        bo3 = bo3_folder()
    except Exception:          # noqa: BLE001 - the list still shows every other row
        bo3 = None
    if not bo3:
        return []
    bo3, out = Path(bo3), []
    for kind in ('mp', 'zm', 'cp'):
        for f in sorted((bo3 / 'map_source' / kind).glob('*.map')):
            target = f.stem.lower()
            if not (bo3 / 'usermaps' / f.stem).is_dir():
                continue
            try:
                raw = f.read_bytes()
            except OSError:
                continue
            if b'cold_war' not in raw:
                continue
            for cw in sorted({m.decode('latin-1').lower() for m in _COLD_WAR_PREFAB.findall(raw)}):
                if cw == target or '%s@%s' % (cw, target) in covered:          # its own map (listed by installed_without_package) / has its package
                    continue
                d = bo3 / 'map_source' / '_prefabs' / 'cold_war' / cw
                prefab = next(iter(sorted(d.rglob('%s_world.map' % cw))), None) if d.is_dir() else None
                if prefab is None:
                    continue
                out.append(dict(map='', name=cw, into=target, kind='map', state='done', parts_made=[], parts_left=[], folder=str(prefab.parent),
                                package='', this_map=False, installed='installed', no_package=True))
    return out


def installed_without_package(listed):
    """(2026-12-21) Cold War maps installed in Black Ops III whose package folder is not found here (an old Greyhound folder deleted, a
    package moved): from Black Ops III itself (usermaps\\<name> + map_source\\_prefabs\\cold_war\\<name>\\<name>_world.map), not already
    in the list. Only Inject world works for them: it needs nothing but Black Ops III's own files."""
    try:
        bo3 = bo3_folder()
    except Exception:          # noqa: BLE001 - the list still shows every export with a package
        bo3 = None
    root = Path(bo3) / 'map_source' / '_prefabs' / 'cold_war' if bo3 else None
    if root is None or not root.is_dir():
        return []
    have = {str(n).lower() for n in listed}
    out = []
    for d in sorted(x for x in root.iterdir() if x.is_dir()):
        n = d.name.lower()
        if n in have or not (Path(bo3) / 'usermaps' / d.name).is_dir():          # a map of its own (not one installed into the user's map)
            continue
        prefab = next(iter(sorted(d.rglob('%s_world.map' % d.name))), None)
        if prefab is None:
            continue
        out.append(dict(map='', name=n, kind='map', state='done', parts_made=[], parts_left=[], folder=str(prefab.parent), package='',
                        this_map=False, installed='installed', no_package=True))
    return out


def _templates_module():
    """the plug-in's cwbo3.templates (the export and install.bat use the same rules), or None when the plug-in is not beside the Map Kit"""
    plug = mexport.bo3_plugin()
    if plug is None:
        return None
    root = str(Path(plug).parent)
    if root not in sys.path:
        sys.path.append(root)          # after the Map Kit's own folders: a same-named folder of ours is never shadowed
    from cwbo3 import templates
    return templates


def map_templates():
    """(2026-12-05) the card's "Map template" row: the templates in this PC's Black Ops III folder, with what each brings (cwbo3/templates.py)"""
    try:
        T = _templates_module()
        if T is None:
            return dict(bo3=None, templates=[], default=dict(zm='ZM Mod Level', mp='MP Mod Level'), why=mexport.bo3_missing('the map template list')[3:])
        out = T.listing()
        for t in out['templates']:
            t['about'] = T.describe(t)
        out['default'] = dict(T.DEFAULT)
        return out
    except Exception as e:          # noqa: BLE001 - the card shows the default and says why
        return dict(bo3=None, templates=[], default=dict(zm='ZM Mod Level', mp='MP Mod Level'), why='%s: %s' % (type(e).__name__, e))


def status(a=None):
    """export-status: written to <plugin data>/export-status.json and printed. Reads which map is loaded in the game (a header read), nothing else."""
    s = pipeline.status()
    out = dict(schema='cw-mapkit-export-status-v1', game_running=bool(s.get('game_running')), export_root=str(EXPORT_ROOT),
               cache_root=str(CACHE_ROOT), home_source=HOME_SOURCE)          # (2026-12-19) the card shows where the Map Kit keeps its cache: never hidden again
    try:
        out['greyhound'] = this_greyhound()
    except Exception:          # noqa: BLE001 - only a label on the card
        pass
    try:          # (2026-12-10) the export running now: the card shows the big red Stop button
        from . import export_control
        out['running_export'] = export_control.running()
    except Exception:          # noqa: BLE001 - no button rather than no card
        out['running_export'] = None
    label = None
    if out['game_running']:
        label = s['label']
        out.update(map_id=s['map_id'], label=label, default_name=default_name(s['map_hash'], label), placements_listed=(MapCache(s['map_id']).dir / 'source' / 'instances.json').is_file())
        old = unfinished(label, s['map_id'])
        if old is not None:
            out['unfinished'] = dict(folder=str(old[0]), name=old[1], parts_made=[q for q in PARTS if q in old[2]], parts_left=[q for q in PARTS if q not in old[2]])
    else:
        out['why'] = s.get('error') or 'Cold War is not running with a map loaded'
    try:          # the game files on disk: ready for the loaded map, and which Cold War folder they are read from (the card shows it)
        from . import offline as _off
        out['game_files'] = _off.state_for_map(s['map_hash']) if out['game_running'] else _off.state_for_map('0')
    except Exception as e:          # noqa: BLE001 - the card says it could not tell
        out['game_files'] = dict(ready=False, why='%s: %s' % (type(e).__name__, e))
    out['exports'] = exports_list(label)
    out['map_templates'] = map_templates()
    text = json.dumps(out, indent=1)
    try:
        f = Path(os.environ.get('GREYHOUND_PLUGIN_DATA') or HERE / 'plugin_data') / 'export-status.json'
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding='utf8')
    except OSError:
        pass
    print(text)
    return 0


def _support_header(a, gs, log):
    """(2026-12-09) written once at the top of the log: what the author needs to help from the log alone (versions, PC, choices, folders)"""
    con = _console()
    if con is None:
        return
    import tempfile
    rows = con.base_rows([p for p in (HERE, mexport.bo3_plugin() and mexport.bo3_plugin().parent) if p])
    try:
        built = time.localtime(GREYHOUND.stat().st_mtime)
        rows.append(('Greyhound', '%s   (built %s %s)' % (GREYHOUND, time.strftime('%Y-%m-%d', built), con.clock12(time.mktime(built)))))
    except OSError:
        rows.append(('Greyhound', '%s   (NOT FOUND)' % GREYHOUND))
    opts = ['%s=%s' % (k, getattr(a, k)) for k in ('kind', 'name', 'resume', 'dest', 'experimental', 'sky_width', 'play_area', 'template', 'yes')
            if getattr(a, k, None) not in (None, False, '')]
    rows.append(('options', ', '.join(opts) or '(none on the command line: the card\'s settings below are used)'))
    card = ['%s=%s' % (k, gs[k]) for k in sorted(gs) if k.startswith(('cwbo3', 'mapexport', 'cwoffline'))]
    rows.append(('card settings', '\n'.join(card) or '(none)'))
    env = con.env_settings()
    rows.append(('environment', '\n'.join('%s=%s' % kv for kv in env) or '(no CWBO3_ / CW_ / GREYHOUND_ variable set)'))
    bo3 = bo3_folder()
    rows.append(('Black Ops III', str(bo3) + '   (chosen in Greyhound, else where install.bat installed last)' if bo3 else 'not known yet (install.bat asks for it)'))
    dest = (getattr(a, 'dest', None) or gs.get('cwbo3dest') or '').strip().strip('"') or str(EXPORT_ROOT)
    rows.append(('output folder', '%s   (%s)' % (dest, con.free_space(dest))))
    work = os.environ.get('CWBO3_WORK') or str(gs.get('cwbo3work') or '').strip().strip('"')
    work = work if work and work.lower() not in ('off', '0', 'no', 'fast') else str(Path(tempfile.gettempdir()) / 'cwbo3')
    rows.append(('temporary files', '%s   (%s)' % (work, con.free_space(work))))
    rows.append(('log file', '%s\n(and <map>_export_log.txt beside the package, once its folder is made)' % log))
    for line in con.support_header('Export map to Black Ops 3 (Cold War Map Kit)', rows):
        print(line)
    print()


def _crash_hook(kind, exc, tb):
    """(2026-12-09) an error nothing caught: the traceback into the window AND the log, then a red banner with the step and the file to send.
    The exit code stays what Python gives an uncaught error (1)."""
    if issubclass(kind, KeyboardInterrupt):
        return sys.__excepthook__(kind, exc, tb)
    try:
        import traceback
        out = sys.stdout
        out.write(''.join(traceback.format_exception(kind, exc, tb)))
        steps = getattr(out, 'steps', None)
        for line in _console().crash_lines(exc, steps.where() if steps is not None else '', _SUPPORT['logs']):
            out.write(line + '\n')
        out.flush()
    except Exception:          # noqa: BLE001 - at least Python's own report
        sys.__excepthook__(kind, exc, tb)


def run(a):
    if not getattr(a, 'in_window', False) and (sys.stdout is None or not sys.stdout.isatty()) and os.name == 'nt' and not getattr(a, 'here', False):
        cmd = [sys.executable, str(HERE / 'mapkit.py'), 'export-bo3', '--in-window'] + [x for k in ('kind', 'name', 'resume', 'dest', 'experimental', 'sky_width', 'play_area', 'template') if getattr(a, k, None) for x in ('--' + k.replace('_', '-'), str(getattr(a, k)))]
        from .common import window_line          # (2026-12-10) the window closes after 'Press any key': no prompt left holding the folder
        line, new_console = window_line(subprocess.list2cmdline(cmd)), getattr(subprocess, 'CREATE_NEW_CONSOLE', 0)
        try:          # outside Greyhound's group of processes: closing Greyhound must not end an export that is running
            subprocess.Popen(line, cwd=str(HERE), creationflags=new_console | 0x01000000)          # CREATE_BREAKAWAY_FROM_JOB
        except OSError:          # this Windows session does not allow it: the window still opens, and it is said
            subprocess.Popen(line, cwd=str(HERE), creationflags=new_console)
            print('Note: keep Greyhound open until the export window says it is done (this PC does not let the window run on its own).')
        print('A window opened: it shows the progress.')
        return 0
    log = Path(os.environ.get('GREYHOUND_PLUGIN_DATA') or HERE / 'plugin_data') / 'export_bo3_last_run.txt'
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = Tee(sys.stdout, open(log, 'w', encoding='utf8'))
        _SUPPORT['logs'] = [log]
    except OSError:
        pass
    gs = greyhound_settings()
    try:
        _support_header(a, gs, log)
    except Exception as e:          # noqa: BLE001 - the header must never stop the export; said
        print('(the support header could not be written: %s: %s)' % (type(e).__name__, e))
    try:          # (2026-12-10) the Stop button: this export and every helper it starts end together when it is stopped
        from . import export_control
        if not export_control.register(getattr(a, 'name', None) or '', log):
            print('Note: the helpers of this export could not be tied to it: if you stop it, a Greyhound working in the background may finish its step first.')
    except Exception as e:          # noqa: BLE001 - never stops the export
        print('(the Stop button could not be set up: %s: %s)' % (type(e).__name__, e))
    _first = getattr(sys.stdout, 'streams', [None])[0]
    if _console() is not None and hasattr(_first, 'flush_partial'):          # the real window (a console): errors nothing caught get the banner
        sys.excepthook = _crash_hook
    kind = (getattr(a, 'kind', None) or gs.get('cwbo3exportkind') or 'map').strip().lower()
    resume = kind.startswith('r')          # explicit: continue an export that did not finish
    kind = 'fxgallery' if kind.startswith('fx') else 'gallery' if kind.startswith('g') else 'map'
    given = (getattr(a, 'resume', None) or (gs.get('cwbo3resumefolder') if resume else '') or '').strip().strip('"')
    resume = resume or bool(getattr(a, 'resume', None))
    print('Export the loaded Cold War map to Black Ops 3: %s' % ('EFFECTS GALLERY (every effect once, in rows, to look at and debug)' if kind == 'fxgallery' else 'GALLERY (every placed model once, in rows)' if kind == 'gallery' else 'RESUME an export that did not finish' if resume else 'FULL MAP (new)'))
    t0 = time.time()

    s = pipeline.status()
    no_game = False
    old = resume_without_game(given) if resume and given else None          # the export the user pointed at knows its own map
    other = bool(s.get('game_running') and old is not None and old[1] != s.get('map_id'))
    if other:
        print('\n!! THE GAME IS ON ANOTHER MAP (%s) than this export (%s). Nothing is read from the game: the export goes on from what is on disk.'
              % (s.get('label') or s.get('map_id'), old[1]))
    if other or not s.get('game_running'):
        no_game = True
        old = old or (resume_without_game(given) if resume else None)          # a resume knows its map from the export itself
        if old is None:
            print('\n!! NOT STARTED: Cold War is not running with a map loaded (%s).\n   Load the map in the game, then press the button again.%s'
                  % (s.get('error', 'no game found'), '\n   (To resume without the game, choose the export\'s folder under "Resume from".)' if resume else ''))
            return 2
        given, map_id = str(old[0]), old[1]
        h = map_id[3:]
        label = MapCache(map_id).manifest().get('label') or map_id
        if not other:
            print('Cold War is not running: resuming from what is on disk. Parts that still need the game will say so.')
        print('Map of this export: %s (%s)' % (label, map_id))
    else:
        map_id, label, h = s['map_id'], s['label'], s['map_hash']
        print('Map in the game: %s (%s)' % (label, map_id))
    plug = mexport.bo3_plugin()
    if plug is None:
        print('\n!! NOT POSSIBLE on this install: ' + mexport.bo3_missing('Export to BO3')[3:])
        return 2
    if not GREYHOUND.exists():
        print('\n!! NOT POSSIBLE: Greyhound.exe was not found (%s).' % GREYHOUND)
        return 2

    cache = MapCache(map_id)
    listed_before = (cache.dir / 'source' / 'instances.json').is_file()
    # A NEW export reads the map from the game every time: placed models, lights and their cookies, effects, sun and sky. A list kept from an
    # earlier day was made by older code (zm_gob_a 2026-11-27: this morning's list had no sky and 4 cookies missing, and the export used it).
    # Only a resume, or a run without the game on this map, uses what is saved.
    need_listing = not listed_before or (kind in ('map', 'gallery') and not resume and not no_game)

    # (2026-11-29) a name typed on the card belongs to the map it was typed for (cwbo3mapnamefor): Nuketown was about to be exported as
    # "zm_zoo_limits", the name typed for zoo an hour before. Another map gets its own default name, and the window says why.
    # (2026-12-04) "clicked": the card did not know the loaded map when Export was pressed (zm_nuke was dropped as "not recorded"); the name
    # in the box when the user pressed Export is theirs for this export
    remembered = (gs.get('cwbo3mapname') or '').strip().lower()
    if remembered and gs.get('cwbo3mapnamefor') == 'clicked' and not getattr(a, 'name', None):
        print('\nThe name on the card (%s) is used: Export was pressed with it while the card did not know the loaded map yet.' % remembered)
    elif remembered and gs.get('cwbo3mapnamefor') != map_id and not getattr(a, 'name', None):
        print('\nNOTE: the name on the card (%s) was typed for another map (%s): this map gets its own name. Type a name on the card to change it.'
              % (remembered, gs.get('cwbo3mapnamefor') or 'not recorded'))
        remembered = ''
    typed = (getattr(a, 'name', None) or remembered or '').strip().lower()
    name = typed or default_name(h, label)
    folder, made = None, {}
    if resume:
        found = unfinished(label, map_id)
        if given:
            folder = resume_folder(Path(given))
            if folder is None:
                print('\n!! NOT STARTED: this is not the folder of an export that can be resumed:\n   %s\n   Pick the folder of the export itself (its name ends in _bo3_map and it has a "parts" folder inside).%s'
                      % (given, '\n   The one found for the loaded map is:\n   %s' % found[0] if found else ''))
                return 2
            made = parts_made(folder)
        elif found is not None:
            folder, made = found[0], found[2]
        else:
            print('\n!! NOTHING TO RESUME: no unfinished full-map export of the loaded map (%s) was found in\n   %s\n   If it is somewhere else, give its folder ("Resume from" in Greyhound, or --resume FOLDER). To begin, choose "Full map (new)".'
                  % (label, '\n   '.join(str(r / mexport._safe(label or map_id)) for r in export_roots())))
            return 2
        if not made:
            print('\n!! NOTHING TO RESUME in %s: none of its parts is finished. Choose "Full map (new)".' % folder)
            return 2
        old_name = sorted(set(made.values()))[0]
        if typed and typed != old_name:
            print('\nNOTE: the name you typed (%s) is not used: a started export keeps the name it was started with, %s.' % (typed, old_name))
        name = old_name
        print('\nRESUMING (name %s).\n   already made: %s\n   still to do:  %s\n   folder: %s'
              % (name, ', '.join(q for q in PARTS if q in made) or 'nothing', ', '.join(q for q in PARTS if q not in made) or 'only the final package', folder))
    elif kind == 'map':
        found = unfinished(label, map_id)
        if found is not None:
            print('\nNOTE: an export of this map is unfinished (%s, still to do: %s) in\n      %s\n      This starts a NEW one and leaves that one as it is. To continue it, choose "Resume" instead.'
                  % (found[1], ', '.join(q for q in PARTS if q not in found[2]), found[0]))
    if not NAME.fullmatch(name):
        print('\n!! NOT STARTED: "%s" cannot be a map name. It starts with zm_ or mp_, then small letters, digits and _ (at most 24).' % name)
        return 2
    if folder is None:
        dest = (getattr(a, 'dest', None) or gs.get('cwbo3dest') or '').strip().strip('"')          # a destination the user chose, else the Map Kit's own
        folder = (Path(dest) if dest else EXPORT_ROOT) / mexport._safe(label or map_id) / (time.strftime('%Y%m%d_%H%M%S') + '_bo3_' + kind)
        print('\nMap name in Black Ops 3: %s%s' % (name, '' if typed else '   (from the map\'s own name; type another in Greyhound to change it)'))
    # ---- the plan, before anything is done
    import tempfile
    work = work_of(folder) if folder.is_dir() and work_of(folder) != folder / 'parts' else None
    if work is None and folder.is_dir() and any((folder / 'parts').glob('*/*')):
        work = folder / 'parts'          # an export started before working files could go elsewhere keeps them in its own folder
    # (2026-12-10) Satellite was exported as "zm_nuke_c", the name of an installed Nuketown: installed, the two would mix in Black Ops III
    # (the first definition wins). A name another Cold War map's export already has is said loudly before Enter, with this map's own name.
    clash = []
    if not resume:
        try:
            mine = 'map_' + str(h)[:8].lower()
            clash = sorted({e.get('map') for e in exports_list() if e.get('name') == name and e.get('map') and e.get('map') != mine})
        except Exception:          # noqa: BLE001 - a check only
            clash = []
        bo3 = bo3_folder()
        installed_other = bool(clash) and bo3 is not None and (Path(bo3) / 'usermaps' / name).is_dir()
        if clash:
            print('\n' + '!' * 78)
            print('!! THE NAME %s IS ALREADY USED BY ANOTHER COLD WAR MAP (%s)%s.' % (name, ', '.join(clash), ', INSTALLED in Black Ops III' if installed_other else ''))
            print('!! Installed side by side, the two would mix (Black Ops III keeps the first definition of every name).')
            print('!! Close this window and type another name on the card (this map\'s own: %s), or press Enter to use %s anyway.' % (default_name(h, label), name))
            print('!' * 78)
    print('\n' + '-' * 78)
    print('WHAT WILL HAPPEN')
    print('  Map in the game:   %s (%s)' % (label, map_id))
    print('  Export:            %s' % ('EFFECTS GALLERY (every effect the map places or its scripts start, once each, read from the game now)' if kind == 'fxgallery' else 'GALLERY (every placed model once, in rows)' if kind == 'gallery' else ('RESUME  -  ' + (', '.join(q for q in PARTS if q not in made) or 'only the final package') + ' still to do' if made else 'FULL MAP  -  a new export, all four parts')))
    print('  Name in BO3:       %s' % name)
    exper = (getattr(a, 'experimental', None) or gs.get('cwbo3experimental') or '').strip().lower()
    exper = '' if exper in ('off', 'none', '0') or kind in ('gallery', 'fxgallery') else exper
    # (2026-12-10) the Advanced options reach the map's READ too (it runs here, before the export starts): CWBO3_LIGHT_GROUP_SCAN is read there
    for _k, _v in advanced_switches(exper):
        os.environ[_k] = _v
    if exper:
        print('  EXPERIMENTAL:      %s of the Cold War map are added as prefabs of their own (they may be wrong: hide or delete their layers in Radiant)' % ('lights, placed effects and reflection probes' if exper == 'all' else exper))
    print('  Package folder:    %s' % (folder / (name + '_bo3_package')))
    # Where the temporary files go: the folder chosen on the export card ("Temporary files", setting cwbo3work), else the CWBO3_WORK
    # environment variable, else the DEFAULT: Windows' temp folder (%TEMP%\cwbo3), deleted when the export is complete.
    _chosen = str(gs.get('cwbo3work') or '').strip().strip('"')
    if _chosen and not os.environ.get('CWBO3_WORK'):
        os.environ['CWBO3_WORK'] = _chosen          # the export (cw_bo3.py map) reads it; the child process gets this environment
    _w = os.environ.get('CWBO3_WORK', '')
    print('  Temporary files:   %s' % (work if work is not None else (folder / 'parts') if _w.lower() in ('off', '0', 'no') else
                                       (str(Path(tempfile.gettempdir()) / 'cwbo3') + '  (Windows\' temp folder, the default)') if not _w or _w.lower() == 'fast' else
                                       _w + '\\<this export>  (chosen on the export card)'))
    _cap = (cache.dir / 'source' / 'bo3_capture') if cache is not None else None
    if _cap is not None and _cap.is_dir() and kind == 'map':
        print('  From the cache:    %s (read from the game by an earlier export: those parts need no game)' % ', '.join(
            p for p in ('models', 'world', 'splines', 'collision') if (_cap / p).is_dir()))
    print('                     (what the export reads from the game before it becomes the package; deleted when the whole map is complete)')
    if need_listing:
        print('  First:             the placed models, lights, effects, sun and sky are read from the game now (a minute or two; every new export reads them fresh)')
    # where that read is kept: the Map Kit's folder for this map, inside Greyhound's own export folder (never a fixed path; the user asked
    # 2026-11-27 "how would any other user know")
    print('  Map data:          %s' % cache.dir)
    print('                     (what is read about this map from the game; it sits in Greyhound\'s export folder: Settings > Output > Export folder)')
    # Cold War's own files on disk: the models the running game does not give, the vista buildings and the collision come from them.
    # Checked here, and set up for this one map before the export when they are not ready, so a first-time user needs nothing beforehand.
    from . import offline as _off
    try:
        off = _off.state_for_map(h) if kind == 'map' else None
    except Exception as e:          # noqa: BLE001 - said; the export still runs
        off = dict(ready=False, zone=None, why='the check failed (%s: %s)' % (type(e).__name__, e), cw=None)
    if off is not None:
        if off.get('ready'):
            print('  Game files:        ready for %s (Cold War folder: %s)' % (off['zone'], off.get('cw') or 'known to the offline tools'))
            print('                     (what the running game does not give, and the collision, are read from Cold War\'s own files)')
        elif off.get('zone') or not off.get('toolkit'):
            print('  Game files:        NOT READY for this map yet (%s).' % off['why'])
            print('                     They are set up FIRST, before the export: once per map, a few minutes, about 1 GB. Nothing is sent anywhere.')
            print('                     It reads YOUR Cold War install: %s' % (('%s  (%s)' % (off['cw'], off.get('cw_how'))) if off.get('cw') else
                                                                          'it is looked for, and if it is not found a window asks for ' + _off.CW_FOLDER_HELP.replace('   Steam', '\n                     Steam')))
        else:
            print('  Game files:        not usable for this map (%s): what the running game does not give stays missing, and there is no collision' % off['why'])
    print('  Black Ops III:     nothing is put there. install.bat in the package does that, when you run it.')
    print('-' * 78)
    # (2026-12-10, a user's first export failed on the echo000 name list, which only the author had) Greyhound's bundled names unless echo000 is
    # installed; when it is not, the window OFFERS it (the user: "shouldn't it auto install and ask them to install it"). Said either way.
    try:
        from . import namedb
        used = namedb.offer(say=print, ask=not getattr(a, 'yes', False))
        print('  Name database:     %s' % ('echo000 (installed)' if used == 'echo000' else 'Greyhound\'s bundled names'))
    except Exception as e:          # noqa: BLE001 - said; the export goes on with the bundled names
        os.environ['CW_NAME_DB'] = 'bundled'
        print('!! the name database check failed (%s: %s): Greyhound\'s bundled names are used' % (type(e).__name__, e))
    if not getattr(a, 'yes', False) and sys.stdin is not None and sys.stdin.isatty():
        try:
            input('Press Enter to start, or close this window to cancel... ')
        except (EOFError, KeyboardInterrupt):
            print('Cancelled. Nothing was changed.')
            return 1
    if off is not None and not off.get('ready') and (off.get('zone') or not off.get('toolkit')):
        print('\nSetting up the game files for this map first (the export starts right after)...', flush=True)
        t_off = time.time()
        try:
            rc = _off.prepare_for_export(off.get('zone') or 'loaded', off.get('cw'))
        except Exception as e:          # noqa: BLE001 - said; the export still runs
            rc = 2
            print('!! the setup stopped: %s: %s' % (type(e).__name__, e))
        after = _off.state_for_map(h)
        if after.get('ready'):
            print('   time: setting up the game files took %.0f s - ready for %s' % (time.time() - t_off, after['zone']))
            # (2026-12-10, a user's Nuketown came out as mp_map_74e4b466) on a PC whose game files were not set up yet the map's own name is
            # known only now: a new export whose name nobody typed takes it (mp_nuketown6), before anything is written under the name
            better = default_name(h, after.get('zone') or '')
            if not typed and not made and NAME.fullmatch(better) and better != name and re.match(r'(zm|mp)_map_[0-9a-f]{8}$', name):
                print('   Map name in Black Ops 3: %s (the map\'s own name, known now that the game files are set up; it was %s)' % (better, name))
                name = better
        else:
            print('\n!! THE GAME FILES ARE NOT READY (%s; setup exit %s). The export goes on: models the running game gives are all exported, but those it does '
                  'not give stay MISSING and the package gets NO COLLISION. Fix what the lines above say, then export again.' % (after.get('why'), rc))
    if kind == 'fxgallery' and not no_game and not need_listing:          # effects are read fresh from the game: what the gallery shows is what is loaded now
        print('\nReading the effects of the loaded map from the game (placements step, read-only; a few minutes)...')
        t_fx = time.time()
        r = pipeline.prepare(dict(force=False, keep_source=False, echo=True, steps=['placements']))
        print('   time: reading the effects took %.0f s%s' % (time.time() - t_fx, '' if r.get('ok', True) else '  (!! %s: the gallery uses what the cache has)' % (r.get('error') or 'it failed')))
    if need_listing and no_game:
        print('\n!! NOT STARTED: the placed models of this export\'s map are not saved, and the game is not on that map. Load the map in Cold War and press Export again.')
        return 2
    if need_listing:
        print('\nReading the placed models, lights, effects, sun and sky of this map from the game...')
        # Only what the export uses: the list of placed models, spline placements, lights, effects, sun and sky. The viewer's own copies of the
        # models, world and splines are NOT made here (the export reads those from the game itself, with pictures): "Prepare this map" makes them.
        t_list = time.time()
        r = pipeline.prepare(dict(force=True, keep_source=False, echo=True, steps=['pools', 'placements']))
        print('   time: reading them took %.0f s' % (time.time() - t_list))
        if not (cache.dir / 'source' / 'instances.json').is_file():
            # (2026-12-10) the step that failed and why, not just "prepared" (a user's window said only that; the reason was in the cache's log)
            why = r.get('error') or ''
            failed = r.get('failed') or []
            steps_log = cache.dir / 'logs' / 'export.log'
            if not why and steps_log.is_file():
                try:
                    lines = [x for x in steps_log.read_text(encoding='utf8', errors='replace').splitlines() if 'FAILED' in x or 'stderr:' in x or 'Error' in x]
                    why = ' | '.join(x.strip() for x in lines[-3:])
                except OSError:
                    pass
            print('\n!! NOT STARTED: the placed models of this map could not be listed%s. Nothing was exported.'
                  % ((' (failed: %s)' % ', '.join(failed)) if failed else ''))
            print('   Why: %s' % (why[-700:] or 'see the lines above'))
            print('   The full log of that step: %s' % steps_log)
            return 2
    folder.mkdir(parents=True, exist_ok=True)
    # THE log of this export, named after the map, beside its package: everything this window says, from the first line (kept for good;
    # export_bo3_last_run.txt in the plug-in's data folder is only the newest run, written over each time). A resumed export adds to it.
    named_log = folder / (name + '_export_log.txt')
    try:
        so_far = log.read_text(encoding='utf8', errors='replace') if log.is_file() else ''
        nf = open(named_log, 'a', encoding='utf8')
        nf.write(('\n' if named_log.stat().st_size else '') + '==== %s %s\n' % (time.strftime('%Y-%m-%d'), time.strftime('%I:%M %p').lstrip('0').lower()) + so_far)
        nf.flush()
        if isinstance(sys.stdout, Tee):
            sys.stdout.streams.append(nf)
        else:
            sys.stdout = Tee(sys.stdout, nf)
        _SUPPORT['logs'] = [named_log] + [x for x in _SUPPORT['logs'] if x != named_log]
    except OSError as e:
        named_log = None
        print('!! the export log could not be written beside the package (%s): only %s has it' % (e, log))
    try:
        if not (folder / 'job.json').is_file() or export_map_id(folder) in (None, map_id):          # the map an export was started on is never changed by a later run
            (folder / 'job.json').write_text(json.dumps(dict(map_id=map_id, kind=kind, name=name, started=time.strftime('%Y%m%d_%H%M%S'))), encoding='utf8')
    except OSError:
        pass
    print()

    cmd = [sys.executable, '-u', str(plug), 'map', '--name', name, '--out', str(folder), '--greyhound', str(GREYHOUND), '--cache', str(cache.dir)]
    cmd += ['--gallery-only'] if kind == 'gallery' else ['--fx-gallery-only'] if kind == 'fxgallery' else []
    cmd += ['--include-hidden']          # the Greyhound button has no hide option: what was hidden in the Map Kit viewer (a left-over list, often the viewer's own budget/class switches) is exported too
    cmd += ['--experimental', exper] if exper else []
    sel = chosen_parts(exper) if kind == 'map' else None          # (2026-12-09) the card's Parts row
    if sel:
        cmd += ['--parts', ','.join(sel)]
        print('Parts: only %s (the card\'s Parts row); left out: %s' % (', '.join(sel), ', '.join(p for p in PARTS if p not in sel)))
    play = str(getattr(a, 'play_area', None) or gs.get('cwbo3playarea') or 'auto').strip().lower()          # the card's "Play area" (playarea.py)
    cmd += ['--play-area', play if (play in ('auto', 'off') or play.isdigit()) else 'auto']
    sky_w = str(getattr(a, 'sky_width', None) or gs.get('cwbo3skywidth') or '').strip()
    cmd += ['--sky-width', sky_w] if exper and 'sky' in exper.replace('all', 'sky') and sky_w in ('1024', '2048', '4096') else []
    # (2026-12-05) the card's "Map template" (cwbo3template; "" = the game's own Mod Level). The export checks it against the name's kind and
    # this PC's templates and says which one install.bat will use (cwbo3/templates.choose)
    tpl = str(getattr(a, 'template', None) or gs.get('cwbo3template') or '').strip()
    cmd += ['--template', tpl] if tpl else []
    if kind == 'map':
        # (2026-12-10, Tundra: "Map template: ZM Basic Level" for mp_tundra - the template was picked while the box said zm_sat) the SAME check
        # the export applies (cwbo3/templates.choose): a template of the other kind is replaced by this kind's default, said loudly here
        T = _templates_module()
        if T is not None and name[:2] in ('zm', 'mp'):
            used, line = T.choose(name[:2], tpl)
            print('Map template: %s' % used + ('' if not line.startswith('!!') else '\n' + line))
            if used != tpl and tpl:
                cmd = [x for x in cmd]          # the export is told the template that fits, not the one that does not
                i = cmd.index('--template')
                cmd[i + 1] = used
        else:
            print('Map template: %s' % (tpl or 'the game\'s own Mod Level for %s_ maps (the default)' % name[:2]))
    env = dict(os.environ, PYTHONIOENCODING='utf-8', GREYHOUND_DIR=str(GREYHOUND.parent))
    env['CWBO3_LOG_FILE'] = str(named_log or log)          # (2026-12-09) the export's crash banner names the file to send
    if no_game:
        env['CWBO3_NO_GAME'] = '1'          # the game is not on this export's map: no part may read it
    # (2026-12-09) the card's ADVANCED OPTIONS ride in the Extras list as name=value entries: set them in the export's environment BEFORE it
    # starts (some switches are read when the export's code loads), and print each one (cw_bo3 map applies and prints them again)
    for k, v in advanced_switches(exper):
        env[k] = v
        print('Advanced option: %s=%s' % (k, v))
    env.pop('PYTHONHOME', None)
    part_t, part = time.time(), None
    times = []
    p = subprocess.Popen(cmd, cwd=str(plug.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf8', errors='replace', env=env)
    last = ''
    try:          # the same log the viewer's route writes: every line with the clock time and the seconds since the start
        dev = open(folder / 'export_log.txt', 'a', encoding='utf8')
        dev.write('\n---- %s  %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), ' '.join(str(c) for c in cmd[2:])))
    except OSError:
        dev = None
    run_t = time.time()
    for line in p.stdout:
        line = line.rstrip('\r\n')
        if dev is not None and line.strip():
            try:
                # a line that already starts with its clock time (the tracer's) gets only the seconds since the start, not a second clock
                if re.match(r'\[\d\d:\d\d:\d\d\]', line):
                    dev.write('[+%5ds] %s\n' % (time.time() - run_t, line))
                else:
                    dev.write('[%s +%5ds] %s\n' % (time.strftime('%H:%M:%S'), time.time() - run_t, line))
                dev.flush()
            except OSError:
                pass
        if line.strip().startswith('PUTTING THE PACKAGE TOGETHER') and part != 'packaging':          # its own entry in the summary: the last
            if part:          # part used to absorb it (mp_sm_amsterdam 2026-11-27: "terrain 38 min" on a map without terrain)
                times.append((part, time.time() - part_t))
            part, part_t = 'packaging', time.time()
        if line.startswith('== '):          # a part begins: say how long the one before took
            if part:
                times.append((part, time.time() - part_t))
            part, part_t = line[3:].strip(), time.time()
            print('', flush=True)          # a blank line before each part: its header is the tracer's ">> part N of M: ..." line
            continue
        if line.strip():
            last = line
        print(line, flush=True)
    code = p.wait()
    if part:
        times.append((part, time.time() - part_t))
    pkg = folder / (name + '_bo3_package')
    print('\n' + '=' * 78)
    print('Time: %d min in all%s' % (round((time.time() - t0) / 60), ''.join('   %s %d min' % (n, round(t / 60)) for n, t in times)))
    steps = getattr(sys.stdout, 'steps', None)          # (2026-12-09) each part: when it began, how long, how it ended (from the tracer's lines)
    con = _console()
    if steps is not None and con is not None and steps.top:
        for st in steps.top:
            print('   %-8s %-44s %-14s %s' % (con.clock12(st['start']), st['label'][:44], con.duration((st['end'] or time.time()) - st['start']),
                                             'done' if st['ok'] else 'STOPPED (error)' if st['ok'] is False else 'did not finish'))
    if (pkg / 'install.bat').is_file():
        print(last if last.startswith(('COMPLETE', 'INCOMPLETE')) else ('The package was made.' if code == 0 else '!! The package was made, but NOT EVERYTHING is in it (see the lines above).'))
        print('\nPACKAGE:  %s' % pkg)
        try:          # (2026-12-09, the user: "logs used to say the amount of gigs it took!")
            files = [f for f in pkg.rglob('*') if f.is_file()]
            print('SIZE:     %.1f GB in %d files (what install.bat copies into Black Ops III, and what you would send someone)' % (
                sum(f.stat().st_size for f in files) / 1024 ** 3, len(files)))
        except OSError:
            pass
        print('INSTALL:  close Radiant and the Launcher, then run install.bat in that folder.')
        try:
            subprocess.Popen(['explorer', str(pkg)])
        except OSError:
            pass
    else:
        print('!! NO PACKAGE WAS MADE (exit %s). The last thing it said:\n   %s' % (code, last))
        print('   What it finished is kept: in the card choose "Resume an export" (not Full map, which starts a new one) and press Export.')
    print('LOG:      %s' % (named_log or log))
    print('          (the same text as this window; with the seconds since the start on every line: %s)' % (folder / 'export_log.txt'))
    if not (pkg / 'install.bat').is_file() or (steps is not None and steps.traceback):          # (2026-12-09) a red last word: what to send
        print('\n*** THE EXPORT DID NOT FINISH (exit %s) at %s; last step: %s' % (code, con.clock12() if con else time.strftime('%I:%M %p'),
                                                                               steps.where() if steps is not None else 'see the lines above'))
        print('*** SEND THIS FILE TO THE AUTHOR:  %s' % (named_log or log))
    # (2026-12-09, the user: "if they exit the terminal is it fine") the export has stopped either way: closing the window loses nothing now
    print('\nFINISHED: you can close this window.' if (pkg / 'install.bat').is_file() else
          '\nSTOPPED: you can close this window (what was finished is kept for "Resume an export").')
    return code
