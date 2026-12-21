"""cw_mapkit: per-map cache for Cold War maps, driven through Greyhound. Models, terrain, probes, brushes, world mesh,
splines and entities only: no images or textures are ever exported or kept.

    python mapkit.py status                 what is loaded in the game, what is cached
    python mapkit.py prepare                use the cache for the loaded map, or build it (first time only)
    python mapkit.py prepare --force        throw the map's cache away and rebuild
    python mapkit.py prepare --steps models,world      rebuild only those steps
    python mapkit.py load                   use the cache for the loaded map; never exports (fails if there is none)
    python mapkit.py verify [MAP_ID]        check a cache for missing or inconsistent files
    python mapkit.py clear [MAP_ID|--all]   delete a map's cache (asks first unless --yes)
    python mapkit.py logs [MAP_ID] [--report]   the export log / one-page report of a map
    python mapkit.py label NAME             give the loaded map a friendly name
    python mapkit.py serve                  start the viewer (http://127.0.0.1:8770/)
    python mapkit.py view [MAP_ID] [--mini] open the native viewer (cw_view.exe) for a cached map
    python mapkit.py offline [--maps all|loaded|NAME]   prepare maps for offline use: asks for the folders, checks, prepares (a window shows progress)

As a Greyhound plugin: Greyhound.exe plugin run cold-war-mapkit <command> [args]
"""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent   # the bundled runtime's ._pth does not add the script folder to sys.path
for _p in (_HERE / 'vendor', _HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import quiet_children  # noqa: E402,F401  (helper programs start without a console window flashing up)
if __name__ == '__main__' and sys.argv[1:2] == ['doctor']:          # (2026-12-21) before the imports below: it must answer on a PC that lacks them
    from mapkit_core import doctor  # noqa: E402
    sys.exit(doctor.main())

import argparse  # noqa: E402
import json  # noqa: E402

from mapkit_core import pipeline  # noqa: E402
from mapkit_core.cache import MapCache, clear_all, list_maps  # noqa: E402
from mapkit_core.common import CACHE_ROOT, human  # noqa: E402


def cmd_status(a):
    s = pipeline.status()
    if s['game_running']:
        print(f"Game: map {s['label']} ({s['map_id']})  cache: " + ('complete' if s['complete'] else 'partial' if s['cached'] else 'none'))
    else:
        print('Game: not attached (' + s.get('error', 'is Cold War running with a map loaded?') + ')')
    print(f'Cache folder: {CACHE_ROOT}')
    for m in s['caches']:
        print(f"  {m['map_id']}  {m['label']:<22} {human(m['bytes']):>9}  {'complete' if m['complete'] else 'partial'}")
    if not s['caches']:
        print('  (no cached maps)')
    return 0


def cmd_prepare(a):
    opts = dict(force=a.force, keep_source=a.keep_source, echo=True, steps=[x for x in (a.steps or '').split(',') if x])
    if a.models_only and not opts['steps']:          # the quick first look: what is placed where, nothing else (a few minutes instead of 10 to 25)
        opts['steps'] = ['pools', 'placements', 'models', 'pack']
    r = pipeline.prepare(opts)
    if r['action'] == 'loaded_cache':
        print(f"Using the cache for {r['label']} ({human(r['bytes'])}). Nothing was exported. Use --force to rebuild.")
        return 0
    print(json.dumps(r, indent=1))
    return 0 if r.get('ok') else 1


def cmd_load(a):
    s = pipeline.status()
    if not s['game_running']:
        print('Cold War is not running with a map loaded.')
        return 2
    if not s['complete']:
        print(f"No complete cache for {s['label']}. Run: python mapkit.py prepare")
        return 1
    v = pipeline.verify(s['map_id'])
    print(f"Cache for {s['label']} loaded ({human(v['bytes'])})" + ('' if v['ok'] else '; problems: ' + '; '.join(v['problems'])))
    return 0 if v['ok'] else 1


def cmd_verify(a):
    mid = a.map_id
    if not mid:
        s = pipeline.status()
        mid = s['map_id']
    r = pipeline.verify(mid)
    print(json.dumps(r, indent=1))
    return 0 if r['ok'] else 1


def cmd_clear(a):
    if a.all:
        maps = list_maps()
        what = f'ALL {len(maps)} cached maps ({human(sum(m["bytes"] for m in maps))})'
    else:
        mid = a.map_id or pipeline.status()['map_id']
        if not mid:
            print('Name a map (python mapkit.py clear MAP_ID) or load one in the game.')
            return 2
        c = MapCache(mid)
        if not c.exists():
            print('No cache for', mid)
            return 0
        what = f'the cache for {mid} ({human(c.size())})'
    if not a.yes:
        try:
            answer = input(f'Delete {what}? [y/N] ').strip().lower()
        except EOFError:   # run from a plugin host or a script with no terminal: never delete without an explicit --yes
            print('No terminal to ask on; add --yes to delete.')
            return 1
        if answer != 'y':
            print('Cancelled.')
            return 1
    n = clear_all() if a.all else (1 if MapCache(mid).clear() else 0)
    print(f'Deleted {n} cache folder(s).')
    return 0


def cmd_logs(a):
    mid = a.map_id or pipeline.status()['map_id']
    if not mid:
        print('Name a map (python mapkit.py logs MAP_ID) or load one in the game.')
        return 2
    text = pipeline.read_log(mid, 'report' if a.report else 'export', a.tail)
    print(text or f'No log for {mid} yet.')
    print(f'\n(folder: {MapCache(mid).dir / "logs"})')
    return 0


def cmd_label(a):
    s = pipeline.status()
    if not s['map_hash']:
        print('Load a map in the game first.')
        return 2
    pipeline.set_label(s['map_hash'], a.name)
    print(f"Labelled {s['map_id']} as {a.name}")
    return 0


def cmd_serve(a):
    import viewer_server
    viewer_server.main(a.port, no_browser=getattr(a, 'no_browser', False))
    return 0


def cmd_view(a):
    import viewer_server
    mid = a.map_id
    if not mid:
        s = pipeline.status()
        mid = s['map_id']
        if not mid:
            print('Name a map (python mapkit.py view MAP_ID) or load one in the game.')
            return 2
    if not MapCache(mid).viewable():
        print(f'No cache for {mid} that the viewer can open. Run: python mapkit.py prepare   (or prepare --models-only for a quick look)')
        return 1
    miss = MapCache(mid).missing_layers()
    if miss:
        print('Models only: not cached for this map yet: ' + ', '.join(miss))
    ok, reason = viewer_server.launch_native(mid, mini=a.mini)
    print(f'Started cw_view for {mid}' if ok else reason)
    return 0 if ok else 1


def cmd_export_status(a):
    from mapkit_core import bo3map
    return bo3map.status(a)


def cmd_export_bo3(a):
    from mapkit_core import bo3map, export_control
    rc = bo3map.run(a)
    export_control.release()          # (2026-12-10) FINISHED: what it leaves open stays. Ctrl+C / closed window / Stop never reach this line
    return rc


def cmd_stop_export(a):
    """(2026-12-10) the big red Stop button on the export card: the running export, its window and every helper it started"""
    import json
    import os
    from pathlib import Path
    from mapkit_core import export_control
    said = []
    rc = export_control.stop(say=lambda s: (said.append(s), print(s)))
    try:          # Greyhound's card reads the answer from <plugin data>/stop-export.json
        d = Path(os.environ.get('GREYHOUND_PLUGIN_DATA') or Path(__file__).resolve().parent / 'plugin_data')
        d.mkdir(parents=True, exist_ok=True)
        (d / 'stop-export.json').write_text(json.dumps(dict(stopped=rc == 0, message=' '.join(said))), encoding='utf8')
    except OSError:
        pass
    return rc


def cmd_package_bo3(a):
    from mapkit_core import bo3map
    return bo3map.package_action(a)


def cmd_open_exports(a):
    """open the folder the Black Ops 3 packages are made in"""
    import subprocess
    from mapkit_core.common import EXPORT_ROOT
    EXPORT_ROOT.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(['explorer', str(EXPORT_ROOT)])
    return 0


def cmd_offline(a):
    from mapkit_core import offline
    return offline.run(a)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('status').set_defaults(fn=cmd_status)
    p = sub.add_parser('prepare')
    p.add_argument('--force', action='store_true')
    p.add_argument('--steps')
    p.add_argument('--models-only', action='store_true', help='cache only the placed models (fast); the viewer opens with the other layers marked as not cached')
    p.add_argument('--keep-source', action='store_true', help='also keep the exported CAST models and full-resolution terrain grids')
    p.set_defaults(fn=cmd_prepare)
    sub.add_parser('load').set_defaults(fn=cmd_load)
    p = sub.add_parser('verify')
    p.add_argument('map_id', nargs='?')
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser('clear')
    p.add_argument('map_id', nargs='?')
    p.add_argument('--all', action='store_true')
    p.add_argument('--yes', action='store_true')
    p.set_defaults(fn=cmd_clear)
    p = sub.add_parser('logs')
    p.add_argument('map_id', nargs='?')
    p.add_argument('--report', action='store_true', help='the one-page summary instead of the full log')
    p.add_argument('--tail', type=int, default=200)
    p.set_defaults(fn=cmd_logs)
    p = sub.add_parser('label')
    p.add_argument('name')
    p.set_defaults(fn=cmd_label)
    p = sub.add_parser('serve')
    p.add_argument('--port', type=int, default=8770)
    p.add_argument('--no-browser', action='store_true', help='do not open the page in the browser (Greyhound shows it in its own Server page)')
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser('offline', help='prepare Cold War maps for offline use: asks for the folders it needs, checks, prepares (see mapkit_core/offline.py)')
    p.add_argument('--cw', metavar='FOLDER', help='the Black Ops Cold War folder (the one with BlackOpsColdWar.exe)')
    p.add_argument('--bo3', metavar='FOLDER', help='the Black Ops III folder (the one with BlackOps3.exe)')
    p.add_argument('--toolkit', metavar='FOLDER', help='another offline toolkit folder to use, or the word bundled for the one that ships with the Map Kit')
    p.add_argument('--data', metavar='FOLDER', help='where the offline tools and what they make are kept (default: cold_war_offline in the Greyhound export folder)')
    p.add_argument('--maps', metavar='WHICH', help='all, loaded (the map in the game now), or code names separated by commas')
    p.add_argument('--check-only', action='store_true', help='find the folders and check what is missing; prepare nothing')
    p.add_argument('--no-tell', action='store_true', help='do not write where the offline side is into the Cold War to BO3 plug-in (tests)')
    p.add_argument('--in-window', action='store_true', help='(set by the command itself when it opens its own window)')
    p.add_argument('--here', action='store_true', help='run in this console even when its output is not a screen (scripts, tests)')
    p.set_defaults(fn=cmd_offline)
    p = sub.add_parser('export-bo3', help='export the map loaded in Cold War to Black Ops 3: full map or gallery, continues an export that did not finish (see mapkit_core/bo3map.py)')
    sub.add_parser('stop-export', help='stop the running Black Ops 3 export: its window and everything it started (what is finished is kept)').set_defaults(fn=cmd_stop_export)
    sub.add_parser('export-status', help='which map is loaded, the name an export would get, and every export made so far with its state and folder (JSON)').set_defaults(fn=cmd_export_status)
    p.add_argument('--dest', metavar='FOLDER', help='where the export folders are made (default: map_kit\\exports in the Greyhound export folder)')
    p.add_argument('--resume', metavar='FOLDER', nargs='?', const='', help='resume an export that did not finish: the folder of that export (without a folder: the one found for the loaded map)')
    p.add_argument('--kind', choices=['map', 'resume', 'gallery', 'fxgallery'], help='map: the whole map; gallery: every placed model once, in rows; fxgallery: every effect once, in rows (default: what was pressed in Greyhound, else map)')
    p.add_argument('--name', help='the map name in Black Ops 3 (default: mp_ or zm_ and the map\'s own number)')
    p.add_argument('--sky_width', '--sky-width', dest='sky_width', choices=['1024', '2048', '4096'], help='EXPERIMENTAL sky: width of the sky picture (default 2048)')
    p.add_argument('--experimental', metavar='KINDS', help='EXPERIMENTAL: lights, fx, probes (comma separated), all, or off (default: what is chosen in Greyhound, else off)')
    p.add_argument('--play-area', dest='play_area', metavar='auto|off|UNITS', help="Black Ops 3's static model limit: auto (default), off, or a foliage radius in units (see cold-war-bo3-materials/cwbo3/playarea.py)")
    p.add_argument('--template', metavar='NAME', help='the Black Ops III map template install.bat makes the map from, e.g. "ZM Basic Level" (default: what is chosen in Greyhound, else the game\'s own Mod Level for the name\'s zm_ / mp_)')
    p.add_argument('--in-window', action='store_true', help='(set by the command itself when it opens its own window)')
    p.add_argument('--here', action='store_true', help='run in this console even when its output is not a screen')
    p.add_argument('--yes', action='store_true', help='do not wait for Enter after showing what will happen')
    p.set_defaults(fn=cmd_export_bo3)
    sub.add_parser('open-exports', help='open the folder the Black Ops 3 packages are made in').set_defaults(fn=cmd_open_exports)
    p = sub.add_parser('package-bo3', help='install or uninstall a finished Black Ops 3 package in a window that shows what will happen and asks first')
    p.add_argument('--action', choices=['install', 'uninstall', 'repair', 'clutter', 'zm', 'mp', 'world', 'collision', 'update', 'into'], help='default: what the card in Greyhound set')
    p.add_argument('--part', help='with --action update: sounds, lights, effects, entities, ropes, decals or uvs (default: what the card set)')
    p.add_argument('--package', metavar='FOLDER', help='the package folder (it has install.bat); default: what the card in Greyhound set')
    p.add_argument('--map', help='(2026-12-21) with --action world and no package: a map installed in Black Ops III whose package folder is gone')
    p.add_argument('--into', help='with --map: the map of yours that Cold War map was installed INTO ("Install into my map")')
    p.set_defaults(fn=cmd_package_bo3)
    p = sub.add_parser('view', help='open the native viewer (cw_view.exe) for a cached map')
    p.add_argument('map_id', nargs='?')
    p.add_argument('--mini', action='store_true', help='small always-on-top window that follows the game camera')
    p.set_defaults(fn=cmd_view)
    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == '__main__':
    main()
