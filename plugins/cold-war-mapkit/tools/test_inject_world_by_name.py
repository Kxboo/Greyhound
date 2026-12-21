"""(2026-12-21) The user: "Does inject world work if the user deleted their previous greyhound which held their packages? For example it's
needed to fix flickering issues". Inject world reads only Black Ops III's own files (the installed world prefab and models, the GDTs, the
compiled map), so a map whose package folder is gone is listed from Black Ops III itself and injected by its name. Checked on a made-up Black
Ops III folder: nothing real is read or written.

    <Greyhound>\\tools\\runtime\\python.exe -I tools\\test_inject_world_by_name.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as N

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from mapkit_core.siblings import need  # noqa: E402
MATERIALS = need('cold-war-bo3-materials')          # found by its id, on sys.path after the Map Kit
from mapkit_core import bo3map  # noqa: E402
ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:400]))
    ok, bad = ok + bool(cond), bad + (not cond)


tmp = Path(tempfile.mkdtemp(prefix='cw_inject_by_name_'))
try:
    bo3 = tmp / 'Black Ops III'
    for d in ('rex/templates', 'bin', 'usermaps/mp_gone', 'usermaps/mp_listed', 'share/raw/maps/mp'):
        (bo3 / d).mkdir(parents=True, exist_ok=True)
    (bo3 / 'BlackOps3.exe').write_bytes(b'')
    for n in ('mp_gone', 'mp_listed', 'mp_into_only'):          # mp_into_only: installed INTO a user's map (no usermaps folder of its own)
        f = bo3 / 'map_source' / '_prefabs' / 'cold_war' / n / 'world' / ('%s_world.map' % n)
        f.parent.mkdir(parents=True)
        f.write_text('iwmap 4\n{\n"classname" "worldspawn"\n}\n{\n"classname" "misc_model"\n"model" "%s_world_0"\n"origin" "0 0 0"\n}\n' % n)

    bo3map.bo3_folder = lambda: bo3
    rows = bo3map.installed_without_package(['mp_listed'])
    check('a map installed in Black Ops III whose package is gone is listed (and only that one)', [r['name'] for r in rows] == ['mp_gone'], rows)
    check('... marked no_package, installed, with its prefab folder', rows and rows[0]['no_package'] and rows[0]['installed'] == 'installed'
          and rows[0]['package'] == '' and rows[0]['folder'].endswith('world'), rows)

    bo3map.EXPORT_ROOT = tmp / 'exports'
    (tmp / 'exports').mkdir()
    bo3map.greyhound_settings = lambda: {}          # this PC's own card settings are not part of the test
    bo3map.installed_elsewhere = lambda: []          # nor the maps really installed on this PC
    rows = bo3map.exports_list()
    check('Your exports shows it with no package (no other exports here)', [(r['name'], r.get('no_package')) for r in rows] == [('mp_gone', True), ('mp_listed', True)]
          or [(r['name'], r.get('no_package')) for r in rows] == [('mp_gone', True)], rows)

    seen = []
    real_popen = bo3map.subprocess.Popen
    bo3map.subprocess.Popen = lambda cmd, **k: seen.append((cmd, k.get('cwd')))
    try:
        r = bo3map.package_action(N(action='world', package=None, map='mp_gone', part=None))
        check('Inject world by name opens its window: cw_bo3.py inject-world --map mp_gone', r == 0 and seen and 'inject-world' in seen[0][0]
              and '--map mp_gone' in seen[0][0], seen)
        check('... from the materials plug-in\'s folder, never from a package', seen and Path(seen[0][1]) == Path(MATERIALS), seen)
        seen.clear()
        r = bo3map.package_action(N(action='world', package=None, map='mp gone; del', part=None))
        check('a name that is not a map name is refused, nothing started', r == 2 and not seen, seen)
        bo3map.greyhound_settings = lambda: {'cwbo3pkgaction': 'world', 'cwbo3pkgfolder': '', 'cwbo3pkgmap': 'mp_gone'}
        r = bo3map.package_action(N(action=None, package=None, map=None, part=None))
        check('the card\'s choice (cwbo3pkgmap) reaches it the same way', r == 0 and seen and '--map mp_gone' in seen[0][0], seen)
        seen.clear()
        bo3map.greyhound_settings = lambda: {'cwbo3pkgaction': 'install', 'cwbo3pkgfolder': '', 'cwbo3pkgmap': 'mp_gone'}
        r = bo3map.package_action(N(action=None, package=None, map=None, part=None))
        check('Install without a package still says no package was chosen', r == 2 and not seen, seen)
        # (2026-12-21 review) --map on the command line wins over the package an earlier card action left in greyhound.json
        bo3map.greyhound_settings = lambda: {'cwbo3pkgaction': 'install', 'cwbo3pkgfolder': str(tmp / 'old_bo3_package'), 'cwbo3pkgmap': ''}
        r = bo3map.package_action(N(action='world', package=None, map='mp_gone', part=None))
        check('--map wins over a package the card chose earlier', r == 0 and seen and '--map mp_gone' in seen[0][0], seen)
        check('... and the window gets the Black Ops III folder the list used (--bo3)', seen and '--bo3' in seen[0][0] and str(bo3) in seen[0][0], seen)
        seen.clear()
    finally:
        bo3map.subprocess.Popen = real_popen
    # (2026-12-21 review) a stale "Not installed" export of the same name does not hide the installed map (no row offered Inject world)
    d = tmp / 'exports' / 'map_12345678' / '20261201_000000_bo3_map'
    (d / 'mp_gone_bo3_package' / 'installer').mkdir(parents=True)
    (d / 'mp_gone_bo3_package' / 'install.bat').write_text('@echo off\r\n')
    (d / 'mp_gone_bo3_package' / 'installer' / 'map.json').write_text('{"maps": [{"name": "mp_gone"}]}')
    (d / 'job.json').write_text('{"name": "mp_gone"}')
    bo3map.greyhound_settings = lambda: {}
    bo3map.installed_state = lambda x: 'not installed'
    rows = bo3map.exports_list()
    check('an old "Not installed" export of mp_gone and the installed mp_gone (package gone) are both listed',
          sorted((r['name'], bool(r.get('no_package'))) for r in rows if r['name'] == 'mp_gone') == [('mp_gone', False), ('mp_gone', True)], rows)

    # (2026-12-21, the user: "Add it first") a Cold War map installed INTO a map of the user's own, package gone: found from that map's .map
    (bo3 / 'map_source' / 'zm').mkdir(parents=True, exist_ok=True)
    (bo3 / 'usermaps' / 'zm_mine').mkdir(parents=True, exist_ok=True)
    (bo3 / 'map_source' / 'zm' / 'zm_mine.map').write_text('iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n// entity 1\n{\nguid "{X}"\n'
                                                       '"classname" "misc_prefab"\n"angles" "0 0 0"\n"model" "_prefabs/cold_war/mp_into_only/'
                                                       'mp_into_only_cold_war.map"\n"origin" "0 0 0"\n}\n')
    (bo3 / 'map_source' / 'mp').mkdir(parents=True, exist_ok=True)
    (bo3 / 'map_source' / 'mp' / 'mp_gone.map').write_text('{\n"classname" "misc_prefab"\n"model" "_prefabs/cold_war/mp_gone/mp_gone_cold_war.map"\n}\n')
    into = bo3map.installed_into_your_maps(set())
    check('a Cold War map installed INTO a map of yours is found from that map (a Cold War map\'s own map is not)',
          [(r['name'], r['into']) for r in into] == [('mp_into_only', 'zm_mine')], into)
    check('... unless a package already lists it', bo3map.installed_into_your_maps({'mp_into_only@zm_mine'}) == [])
    rows = bo3map.exports_list()
    check('Your exports shows it', any(r.get('into') == 'zm_mine' and r['name'] == 'mp_into_only' and r.get('no_package') for r in rows), rows)
    seen = []
    bo3map.subprocess.Popen = lambda cmd, **k: seen.append((cmd, k.get('cwd')))
    try:
        r = bo3map.package_action(N(action='world', package=None, map='mp_into_only', into='zm_mine', part=None))
        check('Inject world by name INTO your map: --map and --into', r == 0 and seen and '--map mp_into_only' in seen[0][0]
              and '--into zm_mine' in seen[0][0], seen)
        seen.clear()
        bo3map.greyhound_settings = lambda: {'cwbo3pkgaction': 'world', 'cwbo3pkgfolder': '', 'cwbo3pkgmap': 'mp_into_only', 'cwbo3pkginto': 'zm_mine'}
        r = bo3map.package_action(N(action=None, package=None, map=None, into=None, part=None))
        check('... the card\'s choice (cwbo3pkginto) reaches it the same way', r == 0 and seen and '--into zm_mine' in seen[0][0], seen)
        seen.clear()
        r = bo3map.package_action(N(action='world', package=None, map='mp_into_only', into='zm mine; x', part=None))
        check('... a name that is not a map name is refused', r == 2 and not seen, seen)
    finally:
        bo3map.subprocess.Popen = real_popen
        bo3map.greyhound_settings = lambda: {}

    # the materials plug-in's side, run for real on the made-up folder: it reads Black Ops III, finds no compiled map and stops before writing
    # cw_bo3.py's own code runs here; the injector it starts runs for real with its output read (in a test there is no console for it to show in)
    import runpy
    calls = []

    def run_child(cmd, **k):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, creationflags=0)
        calls.append((cmd, r.returncode, r.stdout + r.stderr))
        return r.returncode
    real_call, subprocess.call = subprocess.call, run_child
    try:
        cw_main = runpy.run_path(str(Path(MATERIALS) / 'cw_bo3.py'), run_name='cw_bo3_under_test')['main']
        rc = cw_main(['inject-world', '--map', 'mp_gone', '--bo3', str(bo3), '--yes'])
        rc2 = cw_main(['inject-world', '--map', 'mp_into_only', '--into', 'zm_mine', '--bo3', str(bo3), '--yes'])
    finally:
        subprocess.call = real_call
    cmd, crc, out = calls[0] if calls else ([], None, '')
    check('cw_bo3.py inject-world --map runs the injector on Black Ops III by name, no package', '--map' in cmd and 'mp_gone' in cmd
          and '--package' not in cmd and str(bo3) in cmd and cmd[2].endswith('inject_world.py'), cmd)
    check('... which reads the installed prefab and stops before writing (not compiled yet, or a BO3 tool is open)', rc != 0 and crc != 0 and (
        'mp_gone.d3dbsp is not compiled yet' in out or 'close ' in out), out)
    cmd2, crc2, out2 = calls[1] if len(calls) > 1 else ([], None, '')
    check('cw_bo3.py inject-world --map --into: the Cold War map\'s pieces, YOUR map\'s compiled map', '--into' in cmd2 and 'zm_mine' in cmd2
          and 'installed into your map zm_mine' in out2 and ('zm_mine.d3dbsp is not compiled yet' in out2 or 'close ' in out2) and rc2 != 0, out2)
    check('... nothing was written into the made-up Black Ops III', not list((bo3 / 'share').rglob('*.*')), list((bo3 / 'share').rglob('*.*')))
    p = subprocess.run([sys.executable, '-I', str(Path(MATERIALS) / 'cw_bo3.py'), 'inject-world'], capture_output=True, text=True, timeout=120,
                       cwd=str(MATERIALS))
    check('cw_bo3.py inject-world with neither a package nor --map says what to give', p.returncode == 2 and '--map' in p.stdout, p.stdout + p.stderr)

    iw = (Path(MATERIALS) / 'cwbo3' / 'world_inject' / 'inject_world.py').read_text(encoding='utf8')
    check('without a package the receipt goes beside the world prefab (never into the plug-in folder)',
          "rdir = (Path(package) / 'installer') if package else Path(prefab).parent" in iw)
    card = (PLUGIN / 'ui' / 'export_card.js').read_text(encoding='utf8')
    check('the card offers Inject world on such a row and passes the map name', 'if (e.no_package) btn("Inject world"' in card
          and 'cwbo3pkgmap: e.no_package ? e.name : ""' in card)
    check('a Greyhound started before this Map Kit says to restart (instead of "no package was chosen")', '"cwbo3pkgmap" in api.app.settings()' in card
          and 'Restart Greyhound first' in card)
    check('the Inject world dialog says Link only, no Light after it', 'Link only, do not run Light again after it' in card)
    check('the card passes the map of yours (cwbo3pkginto) for an into row', 'cwbo3pkginto: e.no_package && e.into ? e.into : ""' in card
          and '"inside your map " + e.into' in card)
    import json
    m = json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf-8-sig'))
    check('cwbo3pkgmap and cwbo3pkginto are the Map Kit\'s own Greyhound settings', {'cwbo3pkgmap', 'cwbo3pkginto'} <= set(m.get('app_settings', {})))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
