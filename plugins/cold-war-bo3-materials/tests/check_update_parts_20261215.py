"""(2026-12-15) The card's More > Update parts (the user: "targeted updates, repairs, or hotfixes (such as repairing or updating audio) without
requiring a full re-export"): the Map Kit's package-bo3 action 'update' runs cw_bo3.py patch for ONE part, then (installed packages only) the
installer refresh + install.bat like Repair. Checked on a fake package with the real Map Kit code (the window it would open is captured)."""
import json
import re
import subprocess
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUG = HERE.parent
sys.path.insert(0, str(PLUG))
from cwbo3.siblings import plugin_dir  # noqa: E402  (2026-12-21) the Map Kit by its id, never by folder name
KIT = plugin_dir('cold-war-mapkit')
if KIT is None:
    print('the Map Kit plug-in (cold-war-mapkit) is not beside this one: nothing to check')
    sys.exit(1)
sys.path.insert(0, str(KIT))
bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


from cwbo3 import patch as P
from mapkit_core import bo3map as B

steps = [s for v in B.UPDATE_PARTS.values() for s in v]
ok(set(steps) <= set(P.STEPS), 'every part is a real patch step: %s' % steps)
ok(not set(steps) & {'material', 'terrain', 'attached', 'siege'}, 'no part needs the running game')
ok('sounds' in B.UPDATE_PARTS and B.UPDATE_PARTS['sounds'] == ('sounds',), 'sounds can be updated on their own (audio repairs)')

captured = []
real_popen = subprocess.Popen
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    pkg = td / 'mp_test_bo3_package'
    (pkg / 'installer').mkdir(parents=True)
    (pkg / 'install.bat').write_text('@echo off', encoding='utf8')
    cache = td / 'cache'
    cache.mkdir()
    B.map_caches = lambda p: [cache]
    B.mexport.bo3_plugin = lambda: PLUG / 'cw_bo3.py'
    B.subprocess.Popen = lambda cmd, **kw: captured.append((cmd, kw)) or None
    try:
        def run(part, installed):
            captured.clear()
            inst = pkg / 'installer' / 'installed_into.txt'
            if installed:
                inst.write_text(str(td / 'bo3'), encoding='utf8')
            elif inst.exists():
                inst.unlink()
            rc = B.package_action(types.SimpleNamespace(action='update', package=str(pkg), part=part))
            return rc, (captured[0][0] if captured else '')
        rc, cmd = run('sounds', True)
        ok(rc == 0 and 'patch' in cmd and '--steps sounds' in cmd and '--cache' in cmd and str(cache) in cmd, 'installed: patch runs only the sounds step with the map cache')
        ok('refresh-installer' in cmd and 'install.bat' in cmd and cmd.index('patch') < cmd.index('refresh-installer') < cmd.index('install.bat'),
           'installed: then the installer refresh, then install.bat (Repair\'s way), in that order')
        rc, cmd = run('effects', False)
        ok(rc == 0 and '--steps fx_brightness,vehicle_lights' in cmd and 'install.bat' not in cmd, 'not installed: only the package is patched (then Install)')
        captured.clear()
        rc = B.package_action(types.SimpleNamespace(action='into', package=str(pkg), part=None))
        cmd = captured[0][0] if captured else ''
        ok(rc == 0 and 'refresh-installer' in cmd and '-Into ?' in cmd and cmd.index('refresh-installer') < cmd.index('install.bat'),
           'Install into my map: the installer brought up to this Greyhound first (older exports), then install.bat -Into ?')
        rc, cmd = run('nonsense', True)
        ok(rc == 2 and not cmd, 'an unknown part is refused, nothing opens')
    finally:
        B.subprocess.Popen = real_popen

mk = (KIT / 'mapkit.py').read_text(encoding='utf8')
ok("'update'" in mk.split("'package-bo3'", 1)[1].split('set_defaults', 1)[0] and "'--part'" in mk, 'mapkit.py package-bo3 takes --action update and --part')
f = KIT / 'ui' / 'export_card.js'          # (2026-12-21) the Map Kit's own export card
js = f.read_text(encoding='utf8') if f.is_file() else ''
parts = re.findall(r'\["(\w+)", "[^"]+", "[^"]+"\]', js.split('const UPDATE_PARTS = [', 1)[1].split('];', 1)[0]) if 'const UPDATE_PARTS = [' in js else []
ok(parts == list(B.UPDATE_PARTS), 'the card offers exactly the Map Kit\'s parts, same order: %s' % parts)
ok('more.push(["Update parts…"' in js and 'pkgAction("update", e, part, label)' in js and 'cwbo3pkgpart: part || ""' in js, 'More has Update parts…; the chosen part reaches the Map Kit')
ok('if (action === "update")' in js and 'asks first' in js.split('if (action === "update")', 1)[1][:900], 'Update asks first (a dialog that says what will happen)')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
