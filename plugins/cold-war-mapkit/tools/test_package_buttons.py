r"""(2026-12-10) The package buttons under "Your exports": Add clutter (re-planned for the static model limit) and Make a ZM copy.

The user: "re-calculate ... include clutter in the play area, remove foliage from afar; make it an easy patch before a user installs" and, for a
zombies copy of a multiplayer export, "make it for someone else that has this issue". No game, no map cache: small made-up files.
    <Greyhound>\tools\runtime\python.exe -I tools\test_package_buttons.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from mapkit_core.siblings import need  # noqa: E402
MATERIALS = need('cold-war-bo3-materials')          # found by its id, on sys.path after the Map Kit
ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


tmp = Path(tempfile.mkdtemp(prefix='cw_pkgbtn_test_'))
try:
    # the export list: a copy beside an export's own package is a row of its own
    from mapkit_core import bo3map
    d = tmp / 'exports' / 'map_12345678' / '20261210_000000_bo3_map'
    for n in ('mp_test', 'zm_test'):
        (d / (n + '_bo3_package')).mkdir(parents=True)
        (d / (n + '_bo3_package') / 'install.bat').write_text('@echo off\r\n')
    (d / 'job.json').write_text('{"name": "mp_test"}')
    bo3map.EXPORT_ROOT = tmp / 'exports'
    bo3map.greyhound_settings = lambda: {}          # this PC's own card settings (an Output destination) are not part of the test
    bo3map.installed_elsewhere = lambda: []          # (2026-12-21) nor are the maps really installed on this PC (they added rows)
    bo3map.installed_without_package = lambda listed: []          # nor the maps in this PC's Black Ops III whose package is gone
    rows = bo3map.exports_list()
    check('a copy stopped half way (no map.json) is "not finished", not installable', rows[1]['state'] == 'not finished', rows[1])
    (d / 'zm_test_bo3_package' / 'installer').mkdir()
    (d / 'zm_test_bo3_package' / 'installer' / 'map.json').write_text('{}')
    rows = bo3map.exports_list()
    check('the export\'s own package first, the ZM copy as its own row', [r['name'] for r in rows] == ['mp_test', 'zm_test']
          and rows[1].get('copy_of') == 'mp_test' and rows[1]['state'] == 'done' and rows[1]['package'].endswith('zm_test_bo3_package'), rows)

    # (2026-12-10, "why is my Your exports empty??") a finished export whose working folder is gone is "done" from its package's report
    (d / 'mp_test_bo3_package' / 'report').mkdir()
    (d / 'mp_test_bo3_package' / 'report' / 'map_report.json').write_text(
        '{"map": "mp_test", "parts": {"models": true, "world": true, "splines": true, "terrain": true}, "parts_not_made": []}')
    rows = bo3map.exports_list()
    check('a finished export is "done" after its working folder is deleted (its package\'s report says so)', rows[0]['state'] == 'done'
          and rows[0]['parts_made'] == ['models', 'world', 'splines', 'terrain'], rows[0])
    # ... and the card's status still lists the exports when Cold War is not running (the game reader says so with SystemExit)
    from mapkit_core import pipeline

    def _closed():
        raise SystemExit('BlackOpsColdWar.exe is not running')
    keep, pipeline.peek_hash = pipeline.peek_hash, _closed
    try:
        st = pipeline.status()
    except BaseException as e:          # noqa: BLE001
        st = dict(crashed=repr(e))
    finally:
        pipeline.peek_hash = keep
    check('the status survives a closed Cold War (game_running false, the reason kept)', st.get('game_running') is False
          and 'not running' in (st.get('error') or ''), st)
    # (2026-12-10, a user's "None yet." after a complete export in ANOTHER Greyhound folder) the Output destination chosen on the card is
    # listed too, and Add clutter finds the map data beside that export folder
    other = tmp / 'old_greyhound' / 'map_kit'
    e2 = other / 'exports' / 'map_74e4b466' / '20261210_020929_bo3_map'
    (e2 / 'mp_map_74e4b466_bo3_package' / 'report').mkdir(parents=True)
    (e2 / 'mp_map_74e4b466_bo3_package' / 'install.bat').write_text('@echo off\r\n')
    (e2 / 'job.json').write_text('{"map_id": "cw_74e4b4665632b5be", "kind": "map", "name": "mp_map_74e4b466"}')
    (e2 / 'mp_map_74e4b466_bo3_package' / 'report' / 'map_report.json').write_text(
        '{"map": "mp_map_74e4b466", "parts": {"models": true, "world": true, "splines": true, "terrain": true}, "parts_not_made": []}')
    (other / 'cache' / 'cw_74e4b4665632b5be' / 'source').mkdir(parents=True)
    (other / 'cache' / 'cw_74e4b4665632b5be' / 'source' / 'instances.json').write_text('[]')
    keep_gs = bo3map.greyhound_settings
    bo3map.greyhound_settings = lambda: {'cwbo3dest': str(other / 'exports')}
    try:
        names = [r['name'] for r in bo3map.exports_list()]
        caches = bo3map.map_caches(e2 / 'mp_map_74e4b466_bo3_package')
    finally:
        bo3map.greyhound_settings = keep_gs
    check('Your exports lists the Output destination chosen on the card too', 'mp_map_74e4b466' in names and 'mp_test' in names, names)
    check('Add clutter finds the map data beside an export made in another folder', [c.name for c in caches] == ['cw_74e4b4665632b5be'], caches)
    check('a new export takes the map\'s own name once the game files are set up (not mp_map_<hash>)', bo3map.default_name('74e4b4665632b5be', 'mp_nuketown6') == 'mp_nuketown6'
          and "better = default_name(h, after.get('zone') or '')" in (PLUGIN / 'mapkit_core' / 'bo3map.py').read_text(encoding='utf8'))
    # the clutter patch takes entities out by guid and numbers the rest again
    from cwbo3 import patch as PT
    m = tmp / 'm.map'
    m.write_bytes(b'iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n// entity 1\n{\nguid "{AAA}"\n"classname" "misc_model"\n}\n'
                  b'// entity 2\n{\nguid "{BBB}"\n"classname" "misc_model"\n}\n// entity 3\n{\nguid "{CCC}"\n"classname" "misc_model"\n}\n')
    n = PT._remove_guids(m, {'BBB'})
    t = m.read_text()
    check('distant foliage is taken out of the map by its guid, the rest numbered again', n == 1 and '{BBB}' not in t and '{CCC}' in t
          and '// entity 2\n{\nguid "{CCC}"' in t and PT._count_static(m) == 2, t)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

b = (PLUGIN / 'mapkit_core' / 'bo3map.py').read_text(encoding='utf8')
# (2026-12-14) the action list has grown (repair 12-10, world 12-14): each action named, not the exact tuple
check('the package action runs Add clutter and Make a ZM copy', all("'%s'" % x in b.split('if action not in (', 1)[1].split(')', 1)[0] for x in ('install', 'uninstall', 'clutter', 'zm', 'mp', 'repair', 'world', 'collision'))
      and "'--steps', 'clutter'" in b
      and "'rename', str(pkg), '--name', new" in b)
p = (MATERIALS / 'cwbo3' / 'patch.py').read_text(encoding='utf8')
check('the clutter patch plans the limit again WITH clutter and takes the cut foliage out first', "os.environ['CWBO3_CLUTTER'] = '1'" in p
      and '_remove_guids(f, drop)' in p and 'left_out_play_area.txt' in p)
for ui in (PLUGIN / 'ui' / 'export_card.js',):          # (2026-12-21) the Map Kit's own export card
    if ui.is_file():
        a = ui.read_text(encoding='utf8')
        # (2026-12-14, the user: one picker, one row of buttons) Add clutter and the ZM / MP copies moved into the picker's More menu
        check('the card has both buttons (%s)' % ui.name, '["Add clutter"' in a and '["Make a ZM copy"' in a and 'openExportMenu(' in a)
        break
# (2026-12-10) the map's name is the one it was EXPORTED with (the card's name box, else the map's real name): Install never renames
import subprocess as _sp
from types import SimpleNamespace as _N
_seen = []
_keep_popen, _sp.Popen = _sp.Popen, lambda cmd, **k: _seen.append(cmd)
_tmp2 = Path(tempfile.mkdtemp(prefix='cw_install_'))
try:
    _pk = _tmp2 / 'mp_test_bo3_package'
    _pk.mkdir()
    (_pk / 'install.bat').write_text('@echo off\r\n')
    _keep = bo3map.greyhound_settings
    bo3map.greyhound_settings = lambda: {'cwbo3pkgaction': 'install', 'cwbo3pkgfolder': str(_pk), 'cwbo3pkgname': 'zm_other'}
    bo3map.package_action(_N())
    bo3map.greyhound_settings = _keep
finally:
    _sp.Popen = _keep_popen
    shutil.rmtree(_tmp2, ignore_errors=True)
check('Install runs the package\'s own install.bat under its exported name (never a rename)', len(_seen) == 1 and ' rename ' not in _seen[0]
      and 'mp_test_bo3_package' in _seen[0] and 'zm_other' not in _seen[0], _seen)
_seen2 = []
_keep_popen2, _sp.Popen = _sp.Popen, lambda cmd, **k: _seen2.append(cmd)
_tmp4 = Path(tempfile.mkdtemp(prefix='cw_mpcopy_'))
try:
    _pz = _tmp4 / 'zm_test_bo3_package'
    _pz.mkdir()
    (_pz / 'install.bat').write_text('@echo off\r\n')
    _keep = bo3map.greyhound_settings
    bo3map.greyhound_settings = lambda: {'cwbo3pkgaction': 'mp', 'cwbo3pkgfolder': str(_pz), 'cwbo3template': 'ZM Basic Level'}
    _rc_mp = bo3map.package_action(_N())
    bo3map.greyhound_settings = lambda: {'cwbo3pkgaction': 'zm', 'cwbo3pkgfolder': str(_pz)}
    _rc_zm = bo3map.package_action(_N())
    bo3map.greyhound_settings = _keep
finally:
    _sp.Popen = _keep_popen2
    shutil.rmtree(_tmp4, ignore_errors=True)
check('Make an MP copy of a zombies map: rename to mp_ (the ZM template on the card is not used for it); a ZM copy of a zombies map is refused',
      _rc_mp == 0 and len(_seen2) == 1 and '--name mp_test' in _seen2[0] and 'ZM Basic' not in _seen2[0] and _rc_zm == 2, (_rc_mp, _rc_zm, _seen2))
check('the default name is the map\'s real one (shipped list), not mp_map_<id>', bo3map.default_name('74e4b4665632b5be', 'map 74e4b466') == 'mp_nuketown6'
      and (PLUGIN / 'cw_zones.txt').is_file())
# (2026-12-10, the Hybs lessons) Install puts back Radiant's compiled debug shader when missing; the card says which Greyhound runs
_t3 = Path(tempfile.mkdtemp(prefix='cw_tools_shader_'))
try:
    _n1 = bo3map.restore_tools_shader(_t3, say=lambda *a: None)
    _n2 = bo3map.restore_tools_shader(_t3, say=lambda *a: None)
finally:
    shutil.rmtree(_t3, ignore_errors=True)
check('Install puts back the mod tools\' compiled debug_texeldensity shader when it is missing, never twice', _n1 == 36 and _n2 == 0, (_n1, _n2))
_g = bo3map.this_greyhound()
check('the card can say which Greyhound runs (folder, build, code fingerprint)', bool(_g.get('folder')) and len(_g.get('code', '')) == 8, _g)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
