r"""Cold War -> Black Ops 3 materials. Greyhound runs `auto` after a Cold War export when exportgdt_bo3 is on.

    convert FOLDER [FOLDER ...] [--out DIR] [--name SET] [--no-package] [--zip]
                                                             exported folders -> a BO3 set (GDT, images, models, gallery prefab) and a
                                                             drag-and-drop package next to it (<set>_bo3_package: bo3\ + install.bat)
    auto BATCH.json                                          the same, for the folders Greyhound just exported
    package SET_FOLDER [--name SET] [--out DIR] [--add FOLDER ...] [--prefabs FOLDER] [--map FILE zm|mp] [--report FILE ...]
                       [--source TEXT] [--zip] [--copy] [--with-model-text]      a set that already exists (the offline map export's stage set) -> the same package;
                                                             --prefabs: a folder of .map prefabs for map_source/_prefabs/<set>, --map: a whole map
    live (--names-file FILE | --name N ... | --glob G ... | --all) [--set NAME] [--out DIR] [--greyhound EXE] [--largest-lod] [--jobs N]
         [--limit N] [--zip] [--dry-run]                     the running game -> Greyhound export in BO3's own model formats -> set -> package
    share [--out DIR] [--with-tests]                         this plugin (rules, material database, custom material types) as one zip for another user
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quiet_children  # noqa: E402,F401  (helper programs start without a console window flashing up)
if __name__ == '__main__' and sys.argv[1:2] == ['doctor']:          # (2026-12-21) before the imports below: it must answer on a PC that lacks them
    from cwbo3 import doctor  # noqa: E402
    sys.exit(doctor.main())
from cwbo3 import convert, live, mapexport, package, share, splines, terrain, world  # noqa: E402


def root():
    return Path(os.environ.get('GREYHOUND_EXPORT_ROOT') or Path.cwd())


def main(argv):
    ap = argparse.ArgumentParser(prog='cold-war-bo3-materials')
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('convert', help='exported Greyhound folders -> a Black Ops 3 set and a drag-and-drop package')
    c.add_argument('folders', nargs='+')
    c.add_argument('--out')
    c.add_argument('--name')
    c.add_argument('--no-package', action='store_true')
    c.add_argument('--zip', action='store_true')
    a = sub.add_parser('auto', help='used by Greyhound after an export (auto BATCH.json)')
    a.add_argument('batch')
    k = sub.add_parser('package', help='a converted set folder -> an installable package (install.bat, READ ME)')
    k.add_argument('set_folder')
    k.add_argument('--name')
    k.add_argument('--out')
    k.add_argument('--add', nargs='*', default=[])
    k.add_argument('--prefabs')
    k.add_argument('--map', nargs=2, metavar=('FILE', 'FOLDER'))
    k.add_argument('--report', nargs='*', default=[])
    k.add_argument('--source', default='an offline map export')
    k.add_argument('--zip', action='store_true')
    k.add_argument('--copy', action='store_true')
    k.add_argument('--with-model-text', action='store_true')
    v = sub.add_parser('live', help='models read from the running Cold War by name -> a Black Ops 3 set')
    v.add_argument('--names-file')
    v.add_argument('--name', action='append')
    v.add_argument('--glob', action='append')
    v.add_argument('--all', action='store_true')
    v.add_argument('--limit', type=int)
    v.add_argument('--set')
    v.add_argument('--out')
    v.add_argument('--greyhound')
    v.add_argument('--name-db')
    v.add_argument('--largest-lod', action='store_true')
    v.add_argument('--jobs', type=int)
    v.add_argument('--zip', action='store_true')
    v.add_argument('--dry-run', action='store_true')
    w = sub.add_parser('world', help="the map's world surfaces (not models) -> Radiant-sized pieces")
    w.add_argument('--from', dest='source')
    w.add_argument('--materials', nargs='*', default=[])
    w.add_argument('--set')
    w.add_argument('--prefix')
    w.add_argument('--out')
    w.add_argument('--cell', type=float)
    w.add_argument('--zip', action='store_true')
    sp = sub.add_parser('splines', help='rails, pipes and cables bent along a path -> baked models')
    sp.add_argument('--from', dest='source')
    sp.add_argument('--materials', nargs='*', default=[])
    sp.add_argument('--cache')
    sp.add_argument('--set')
    sp.add_argument('--prefix')
    sp.add_argument('--out')
    sp.add_argument('--cell', type=float)
    sp.add_argument('--zip', action='store_true')
    tr = sub.add_parser('terrain', help="the map's terrain -> a Radiant prefab")
    tr.add_argument('--set')
    tr.add_argument('--out')
    tr.add_argument('--budget', type=int)
    tr.add_argument('--material')
    tr.add_argument('--zip', action='store_true')
    tr.add_argument('--cache', metavar='MAP_KIT_CACHE_FOLDER', help='the Map Kit cache of the map: the inputs of the terrain material are kept there and used again by the next export')
    tr.add_argument('--heights', metavar='JSON', help='terrain heights saved by an earlier run (its _work/terrain.json): build without the game')
    tr.add_argument('--result', metavar='FILE', help='also write the outcome as JSON {package, status, problem} (Greyhound reads it)')
    tr.add_argument('--install-to', metavar='FOLDER', help='the Black Ops III folder: when the package is made, its installer opens on this folder')
    lg = sub.add_parser('lights', help='EXPERIMENTAL: Cold War light records -> Black Ops 3 light entities, each labelled with what controls it')
    lg.add_argument('capture', metavar='CAPTURE.json', help='the light records (and exploder table) of the map')
    lg.add_argument('--exploders', metavar='FILE', help='the light-exploder table, when it is in a file of its own')
    lg.add_argument('--out', required=True)
    lg.add_argument('--name')
    lg.add_argument('--jobs', type=int)
    lg.add_argument('--effects', metavar='FOLDER', help='the decoded effects of the map (*.bocwfx; the Map Kit cache has them in source/fx_effects): animated lights are read from them')
    lg.add_argument('--cookies', metavar='FOLDER', help='the cookie pictures the lights name, as PNG (the Map Kit cache has them in source/light_cookies)')
    fp = sub.add_parser('fx-placements', help='EXPERIMENTAL: where the placed effects are and what switches each one (the effects themselves are not exported yet)')
    fp.add_argument('capture', metavar='CAPTURE.json')
    fp.add_argument('--out', required=True)
    fp.add_argument('--name', required=True)
    fp.add_argument('--effects', metavar='FOLDER', help='the decoded effects of the map (result.json + *.efx; the Map Kit cache has them in source/fx_effects): put in the package')
    fp.add_argument('--fx-folder', help='the folder under share/raw/fx the effect files will be in (default: cold_war/<name>)')
    un = sub.add_parser('uninstall', help='take installed packages out of a Black Ops III folder again, losing nothing (dry run unless --apply)')
    un.add_argument('packages', nargs='+', metavar='PACKAGE_FOLDER')
    un.add_argument('--bo3', metavar='FOLDER', help='the Black Ops III folder (default: the one the package installer used last)')
    un.add_argument('--backup', metavar='FOLDER', help='where changed files and maps are moved to')
    un.add_argument('--keep-maps', action='store_true', help='leave the maps the package created where they are')
    un.add_argument('--keep-cache', action='store_true', help="leave the tools' converted copies (share/assetconvert)")
    un.add_argument('--no-database', action='store_true')
    un.add_argument('--apply', action='store_true', help='do it (without this it only lists)')
    un.add_argument('--ask', action='store_true', help='list what would be removed, ask, then do it')
    un.add_argument('--allow-undefined', action='store_true', help='remove even when another installed package needs a definition no package can give back (listed)')
    un.add_argument('--other-package', action='append', default=[], metavar='PACKAGE_FOLDER',
                    help='the package of another Cold War map that is installed here but was MOVED (the installer\'s list still names the old folder); repeatable')
    un.add_argument('--allow-missing-packages', action='store_true',
                    help='remove even when another installed Cold War map\'s package cannot be found (what it borrowed from this package is then NOT checked)')
    sc = sub.add_parser('selfcontained', help='is an exported package a STANDALONE hand-off? (everything it names is inside it, nothing of this PC)')
    sc.add_argument('package', metavar='PACKAGE_FOLDER')
    sc.add_argument('--bo3', metavar='FOLDER', help='a Black Ops III folder: tells names other ports define there from the game\'s own')
    sc.add_argument('--json', metavar='FILE', help='write the full report here')
    ho = sub.add_parser('handoff', help='a clean copy of a map package to SEND to someone: without this PC\'s install records, backups and work folders')
    ho.add_argument('package', metavar='PACKAGE_FOLDER')
    ho.add_argument('--out', metavar='FOLDER', help='where the copy goes (default: beside the package, <package>_handoff)')
    ho.add_argument('--zip', action='store_true', help='also a .zip of the copy')
    mp = sub.add_parser('map', help='the whole map loaded in Cold War -> one Black Ops 3 package (what the Greyhound card runs)')
    mp.add_argument('--name', required=True)
    mp.add_argument('--cache')
    mp.add_argument('--out')
    mp.add_argument('--parts')
    mp.add_argument('--greyhound')
    mp.add_argument('--force', action='store_true')
    mp.add_argument('--fill-from', action='append', default=[], metavar='FOLDER',
                    help='an earlier exported set, a package, or a folder of sets: models the running game does not give are taken from there (repeatable)')
    mp.add_argument('--collision', metavar='FILE.npz', help='a collision package made earlier (default: read from the game files when the offline toolkit is set up)')
    mp.add_argument('--no-collision', dest='collision', action='store_const', const='off', help='leave the collision package out')
    mp.add_argument('--live-only', action='store_true',
                    help='the LIVE reference: every model from the running game only; nothing is filled in from earlier sets or the game files (missing is listed)')
    mp.add_argument('--no-offline-export', dest='offline_export', action='store_false',
                    help='do not start the offline exporter for models the running game does not give (earlier sets are still looked in)')
    mp.add_argument('--include-hidden', action='store_true', help='also export what is hidden in the Map Kit viewer (default: hidden models and placements are left out)')
    mp.add_argument('--play-area', default='auto', metavar='auto|off|UNITS',
                    help="Black Ops 3's static model limit (65,536): auto = keep everything that fits, over it cut foliage farthest from the play area first (listed); "
                         "off = cut nothing (an export over the limit says so loudly); a number = cut foliage farther than that from the play area. Collision is kept "
                         "in the play area + 2,048 units unless off")
    mp.add_argument('--template', metavar='NAME',
                    help='the Black Ops III map template install.bat makes the map from (a folder in rex\\templates, e.g. "ZM Basic Level"); '
                         'default: the game\'s own "ZM Mod Level" / "MP Mod Level" for the name\'s zm_ / mp_. One of the other kind or not on this PC: the default, said')
    mp.add_argument('--experimental', metavar='KINDS', help='EXPERIMENTAL, off by default, comma separated: lights, fx, probes, sky, siege (animated props), grade (colour grade), entities (entities + sounds), clutter; all = lights, fx, probes, sky only - added to the map as prefabs of their own, from the Map Kit cache')
    mp.add_argument('--sky-width', type=int, choices=[1024, 2048, 4096], help='EXPERIMENTAL sky: the width of the sky picture (default 2048; Cold War stores 8192)')
    mp.add_argument('--gallery', action='store_true', help='also create <name>_gallery: every exported model once, in rows')
    mp.add_argument('--gallery-only', action='store_true', help='only the models and a gallery map called <name>')
    mp.add_argument('--fx-gallery-only', action='store_true', help='only the effects: a map called <name> with every effect of the map once, in rows (to look at / debug them)')
    mp.add_argument('--zip', action='store_true')
    pa = sub.add_parser('patch', help='bring a finished map package up to later fixes without exporting the map again (lights, attached parts, animated props, materials)')
    pa.add_argument('package', metavar='PACKAGE_FOLDER')
    pa.add_argument('--cache', required=True, help='the Map Kit cache of the map (the folder with source/instances.json)')
    pa.add_argument('--name', help='the map name (default: from the package folder)')
    pa.add_argument('--steps', help='comma separated: lights, attached, siege, material, sea, terrain, minimap, fx_brightness, lods, vehicle_lights, dupes, names, pictures, stubs, ramps, vehicle_poses, ropes, entities, sounds, collision, cookie_limit, scenes, scene_fx, terrain_decals, skirts, glow_glass, colour_sets, fx_models (default: lights,attached,siege)')
    pa.add_argument('--also', action='append', metavar='GDT', help='step lods: another GDT to update the same way (LODBiasPercent lines only), e.g. the installed copy (copied to the backup first; repeatable)')
    pa.add_argument('--also-prefab', action='append', metavar='MAP', help='step vehicle_lights: another effect prefab to update the same way, e.g. the installed <map>_cw_fx.map (copied to the backup first; repeatable)')
    pa.add_argument('--material', help='material(s) to convert again from the running game, comma separated (with the step material)')
    pa.add_argument('--material-from', metavar='FOLDER', help='Greyhound material export made earlier (text + pictures): used instead of the running game')
    pa.add_argument('--minimap-picture', metavar='FILE', help='the minimap picture (i_compass_map_<map>.png) when neither the map cache nor the running game has it')
    pa.add_argument('--backup', help='where the package\'s text files are copied first')
    pa.add_argument('--work', help='a folder for temporary files')
    pa.add_argument('--terrain-heights', metavar='TERRAIN.json', help='step terrain: the heights an earlier export read (its terrain/_work/terrain.json, '
                    'with _heights.npy and _slots.npy beside it): Cold War need not be running; the shader inputs come from the map cache when it keeps them')
    pa.add_argument('--from', dest='from_', action='append', metavar='FOLDER', help='steps pictures, stubs: a package or set the offline route made for the same map (repeatable)')
    pa.add_argument('--installed', action='store_true', help='steps dupes, names, pictures, stubs, ramps: change the installed copy too (installer records updated, gdtdb /update)')
    pa.add_argument('--undo', metavar='BACKUP_FOLDER', help='put back what the steps dupes / names / pictures / stubs recorded in that backup folder')
    pa.add_argument('--greyhound', help='Greyhound.exe (its package_index name tables, step names)')
    rn = sub.add_parser('rename', help='a finished map package under another map name (a new package beside the old one; zm_ / mp_ sets the kind)')
    rn.add_argument('package', metavar='PACKAGE_FOLDER')
    rn.add_argument('--name', required=True, help='the new map name, e.g. zm_nuke')
    rn.add_argument('--out', help='the new package folder (default: <name>_bo3_package beside the old one)')
    rn.add_argument('--template', help='the Black Ops III template the installer makes the map from, e.g. "ZM Basic Level" (default: ZM / MP Mod Level by the kind)')
    ri = sub.add_parser('refresh-installer', help='REPAIR: bring the installer inside a map package up to this Greyhound (then run its install.bat); nothing else changes')
    ri.add_argument('package', metavar='PACKAGE_FOLDER')
    iw = sub.add_parser('inject-world', help='after Compile + Light: the world drawn as world surfaces instead of placed models (then Link); '
                        'brings inject_world.bat into the package first')
    iw.add_argument('package', metavar='PACKAGE_FOLDER', nargs='?')
    iw.add_argument('--map', help='(2026-12-21) instead of a package: a map installed in Black Ops III whose package folder is gone '
                    '(Inject world reads only Black Ops III\'s own files)')
    iw.add_argument('--bo3', help='with --map: the Black Ops III folder (default: the one chosen in Greyhound, else the one install.bat used last)')
    iw.add_argument('--into', help='with --map: the map of yours the Cold War map was installed INTO ("Install into my map"); its compiled map is injected')
    iw.add_argument('--yes', action='store_true', help='(kept for older callers) it never asks: the card\'s dialog is the question')
    sk = sub.add_parser('sound-check', help='READ ONLY (2026-12-15): an installed map\'s sounds checked for the faults found by ear before - '
                        'wrong-state variants (the Nuketown wind), bad / silent files, loop clicks, sounds that name nothing, duplicates')
    sk.add_argument('package', metavar='PACKAGE_FOLDER')
    sk.add_argument('--cache', help='the map\'s Map Kit cache folder (needed for the wrong-state check)')
    sk.add_argument('--report', help='write every fault to this json file')
    h = sub.add_parser('share',help='a shareable copy of this plug-in; refuses when any file names a folder of this PC')
    h.add_argument('--out')
    h.add_argument('--with-tests', action='store_true')
    o = ap.parse_args(argv)
    if o.cmd == 'live':
        return live.run(o, convert, package)
    if o.cmd == 'world':
        return world.run(o, convert, package)
    if o.cmd == 'splines':
        return splines.run(o, convert, package)
    if o.cmd == 'terrain':
        return terrain.run(o, package)
    if o.cmd == 'lights':
        from cwbo3 import lights
        return lights.run(o)
    if o.cmd == 'fx-placements':
        from cwbo3 import fxplace
        return fxplace.run(o)
    if o.cmd == 'uninstall':
        from cwbo3 import uninstall
        return uninstall.run(o)
    if o.cmd == 'handoff':
        from cwbo3 import handoff
        return handoff.run(o)
    if o.cmd == 'selfcontained':
        from cwbo3 import selfcontained
        return selfcontained.main([o.package] + (['--bo3', o.bo3] if o.bo3 else []) + (['--json', o.json] if o.json else []))
    if o.cmd == 'map':
        return mapexport.run(o, convert)
    if o.cmd == 'patch':
        from cwbo3 import patch
        return patch.run(o)
    if o.cmd == 'rename':
        from cwbo3 import rename
        return rename.run(o)
    if o.cmd == 'refresh-installer':          # (2026-12-10) the Repair button on the export card
        from cwbo3 import installer_refresh
        return installer_refresh.main([o.package])
    if o.cmd == 'inject-world':          # (2026-12-14) the Inject world button on the export card; inject_world.bat does the same
        import subprocess
        # (2026-12-21, the user: "Does inject world work if the user deleted their previous greyhound which held their packages?") it reads
        # only Black Ops III's own files (the installed world prefab and models, the GDTs, the compiled map): by the map's name, no package
        if o.map and not o.package:
            from cwbo3 import templates as _tpl
            bo3 = _tpl.bo3_folder(o.bo3) if o.bo3 else _tpl.bo3_folder()
            if bo3 is None:
                print('!! no Black Ops III folder found%s: choose it in Greyhound\'s settings, or give --bo3 <folder>' % (
                    ' at %s' % o.bo3 if o.bo3 else ''))
                return 2
            iw = Path(__file__).resolve().parent / 'cwbo3' / 'world_inject' / 'inject_world.py'
            print('Inject world for %s%s from Black Ops III\'s own files (%s); no package needed' % (
                o.map, ' inside your map %s' % o.into if o.into else '', bo3), flush=True)
            # (2026-12-21, the user: "why the heck do they need to type yes makes no sense") the card's dialog already asked: the window writes
            # without a second YES (a copy of the compiled map is still kept beside it)
            return subprocess.call([sys.executable, '-I', str(iw), '--map', o.map.lower(), '--bo3', str(bo3), '--in-place']
                                   + (['--into', o.into.lower()] if o.into else []))
        if not o.package:
            print('!! give the package folder, or --map <name> for a map installed in Black Ops III')
            return 2
        from cwbo3 import package as _pkg
        pkg = Path(o.package).resolve()
        if not ((pkg / 'installer' / 'map.json').is_file() or (pkg / 'map.json').is_file()):
            print('!! %s is not a map package (no map.json): nothing to inject' % pkg)
            return 2
        n = _pkg.write_world_inject(pkg)
        if n:
            print('inject_world.bat and its scripts brought into the package (%d files)' % n)
        return subprocess.call([sys.executable, '-I', str(pkg / 'installer' / 'inject_world' / 'inject_world.py'), '--package', str(pkg), '--in-place'])
    if o.cmd == 'sound-check':          # (2026-12-15) cwbo3/audio_check.py: read only
        from cwbo3 import audio_check
        return audio_check.main_package(o.package, o.cache, o.report)
    if o.cmd == 'share':
        return 0 if share.build(o.out or Path.cwd(), o.with_tests) else 1
    if o.cmd == 'package':
        sd = Path(o.set_folder)
        name = o.name or sd.name
        extra = [(p, 'map_source/_prefabs/%s/%s' % (name, p.name)) for p in sorted(Path(o.prefabs).glob('*.map'))] if o.prefabs else []
        if o.map:
            extra.append((Path(o.map[0]), 'map_source/%s/%s' % (o.map[1], Path(o.map[0]).name)))
        package.build(sd, name, Path(o.out) if o.out else sd.parent, source=o.source, extra_roots=o.add, extra_files=extra, reports=o.report, link=not o.copy, zip_=o.zip, model_text=o.with_model_text)
        return 0
    if o.cmd == 'auto' and os.environ.get('CWBO3_AUTO', '').lower() == 'off':          # a caller (cw_bo3.py live) makes the set itself
        print('automatic conversion is off (CWBO3_AUTO=off)', file=sys.stderr)          # not on stdout: Greyhound passes it on in front of its own JSON result
        return 0
    if o.cmd == 'auto':
        b = json.loads(Path(o.batch).read_text(encoding='utf-8-sig'))
        folders, name, out, roots = b['folders'], b.get('name'), b.get('out'), b.get('image_roots') or []
    else:
        folders, name, out, roots = o.folders, o.name, o.out, []
    folders = [f for f in folders if Path(f).is_dir()]
    if not folders:
        print('no exported folders to convert')
        return 0
    name = re.sub(r'[^a-z0-9_]+', '_', (name or (Path(folders[0]).name if len(folders) == 1 else 'cw_' + time.strftime('%Y%m%d_%H%M%S'))).lower()).strip('_') or 'cw_set'
    if len(name) > 40:
        name = name[:40]
    out = Path(out) if out else root() / 'black_ops_cw' / 'bo3_materials' / name
    res = convert.run(folders, out, name, image_roots=[r for r in roots if Path(r).is_dir()])
    manifest = None
    if not getattr(o, 'no_package', False):          # the drag-and-drop package, next to the set (files are linked, not copied, on the same drive)
        manifest = package.build(out, name, out.parent, source='a live Greyhound export', reports=[out / 'material_report.json'], zip_=getattr(o, 'zip', False))
    if o.cmd == 'auto' and b.get('result'):          # Greyhound's window waits for this file: where the package is and what is in it
        done = dict(schema='cw-bo3-result-v1', set=name, folder=str(out), package=str(out.parent / (name + '_bo3_package')) if manifest else '',
                    models=(manifest or {}).get('models'), materials=(manifest or {}).get('materials'), images=(manifest or {}).get('images'),
                    image_failures=len(res['image_failures']))
        Path(b['result']).write_text(json.dumps(done, indent=1), encoding='utf8')
    return 0 if not res['image_failures'] else 2


REPORTED = ('map', 'patch', 'rename')          # the commands a user runs in a window: a support line first, a banner on an error


def main_reported(argv):
    """main; for the window commands also (2026-12-09) one support line at the start, and on an error nothing caught: the traceback (on
    stderr, as before), the step it was in and the file to send to the author (cwbo3/console.py). The exit code stays 1, as before."""
    cmd = next((x for x in argv if not x.startswith('-')), '')
    if cmd not in REPORTED:
        return main(argv)
    from cwbo3 import console
    try:
        print('SUPPORT  cw_bo3.py %s: %s, Python %s, %s, started %s, %s' % (
            cmd, console.plugin_version(Path(__file__).resolve().parent), sys.version.split()[0], console.windows_version(),
            console.date_long(), console.clock12()), flush=True)
    except Exception:          # noqa: BLE001 - never worth stopping for
        pass
    try:
        return main(argv)
    except Exception as e:          # noqa: BLE001 - reported, then exit 1 like an uncaught error
        import traceback
        try:
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        traceback.print_exc()
        try:
            from cwbo3 import trace
            where = ' > '.join(s['label'] for s in list(trace._stack))
        except Exception:          # noqa: BLE001
            where = ''
        log = os.environ.get('CWBO3_LOG_FILE')
        for line in console.crash_lines(e, where or 'cw_bo3.py ' + cmd, [log] if log else [], resume_hint=cmd == 'map',
                                       what='THE EXPORT' if cmd == 'map' else 'cw_bo3.py ' + cmd.upper()):
            print(line, file=sys.stderr)
        sys.stderr.flush()
        return 1


if __name__ == '__main__':
    sys.exit(main_reported(sys.argv[1:]))
