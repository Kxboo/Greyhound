"""(2026-12-10) Repair an installed map without exporting again: cw_bo3.py refresh-installer brings an old package's installer up to this
Greyhound (nothing else changes, everything replaced is kept), the card lists packages installed from other Greyhound folders, and the
Repair action runs refresh-installer then install.bat in one window."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3 import installer_refresh as R, package          # noqa: E402

ok = bad = 0


def check(what, cond, info=''):
    global ok, bad
    if cond:
        ok += 1; print('ok  ', what)
    else:
        bad += 1; print('BAD ', what, info)


tmp = Path(tempfile.mkdtemp(prefix='repair_'))
exp = tmp / 'exports' / 'map_74e4b466' / '20261209_153146_bo3_map'
pkg = exp / 'zm_nuked_bo3_package'
(pkg / 'installer').mkdir(parents=True)
(pkg / 'bo3' / 'source_data').mkdir(parents=True)
(pkg / 'bo3' / 'source_data' / 'x.gdt').write_text('model data', encoding='utf8')
(pkg / 'install.bat').write_bytes(b'@echo off\r\nold install\r\n')
(pkg / 'installer' / 'install.ps1').write_text('# old installer\r\n', encoding='utf8')
(pkg / 'installer' / 'material_conflicts.py').write_text('# old\n', encoding='utf8')
(pkg / 'installer' / 'map.json').write_text(json.dumps(dict(maps=[dict(name='zm_nuked', kind='zm')])), encoding='utf8')
(exp / 'job.json').write_text(json.dumps(dict(map_id='cw_74e4b4665632b5be', name='zm_nuked', started='20261209_153146')), encoding='utf8')

done = R.refresh(pkg, say=lambda s: None)
check('the new install.ps1 is in the package', (pkg / 'installer' / 'install.ps1').read_bytes() ==
      package.INSTALL_PS1.replace('\r\n', '\n').replace('\n', '\r\n').encode('utf8'))
check('the new install.bat is in the package', (pkg / 'install.bat').read_bytes() == package.INSTALL_BAT.encode('ascii'))
check('material_conflicts.py is this Greyhound\'s (package wins + picture check)', b'def package_wins' in (pkg / 'installer' / 'material_conflicts.py').read_bytes())
check('uninstall.bat and fix_materials.bat are written', (pkg / 'uninstall.bat').is_file() and (pkg / 'fix_materials.bat').is_file())
keep = list((pkg / 'installer').glob('before_repair_*'))
check('the replaced files are kept', len(keep) == 1 and (keep[0] / 'install.bat').read_bytes() == b'@echo off\r\nold install\r\n'
      and (keep[0] / 'installer' / 'install.ps1').is_file(), [p.name for p in keep])
mj = json.loads((pkg / 'installer' / 'map.json').read_text(encoding='utf8'))
check('map.json gets the Cold War map id from job.json (what install.bat compares)', mj.get('cw_map_id') == '74e4b4665632b5be' and mj.get('exported') == '20261209_153146', mj)
check('map.json keeps its maps', mj['maps'][0]['name'] == 'zm_nuked')
check('nothing else in the package changes', (pkg / 'bo3' / 'source_data' / 'x.gdt').read_text(encoding='utf8') == 'model data')
check('a record is written', json.loads((pkg / 'installer' / 'repair_log.json').read_text(encoding='utf8'))[-1]['replaced'])
done2 = R.refresh(pkg, say=lambda s: None)
check('a second repair changes nothing', not done2['replaced'] and not done2['added'] and not done2['map_json'], done2)
os.rename(exp / 'job.json', exp / 'job.json.off')
check('without job.json the id comes from the map_<id> folder', R.identity(pkg) == ('74e4b466', '20261209_153146'), R.identity(pkg))
r = subprocess.run([sys.executable, str(ROOT / 'cw_bo3.py'), 'refresh-installer', str(tmp / 'nothing_here')], capture_output=True, text=True)
check('a folder that is not a package is refused, loudly', r.returncode == 2 and 'NOT REPAIRED' in r.stdout, r.stdout + r.stderr)

# the Map Kit: packages installed from another Greyhound folder are listed; Repair runs refresh-installer then install.bat
mk = ROOT.parent / 'cold-war-mapkit'
if (mk / 'mapkit_core' / 'bo3map.py').is_file():
    lad = tmp / 'lad'
    (lad / 'cw_bo3_package').mkdir(parents=True)
    (lad / 'cw_bo3_package' / 'installed_packages.txt').write_text(str(pkg) + '\n' + str(tmp / 'gone_bo3_package') + '\n', encoding='utf8')
    (pkg / 'installer' / 'installed_files.txt').write_text('source_data\\x.gdt\n', encoding='utf8')
    (pkg / 'installer' / 'installed_into.txt').write_text(str(tmp / 'bo3'), encoding='utf8')
    (tmp / 'bo3' / 'source_data').mkdir(parents=True)
    (tmp / 'bo3' / 'source_data' / 'x.gdt').write_text('model data', encoding='utf8')
    os.environ['LOCALAPPDATA'] = str(lad)
    sys.path.insert(0, str(mk))
    from mapkit_core import bo3map          # noqa: E402
    el = bo3map.installed_elsewhere()
    check('an installed package of another folder is found; a gone one is not', [str(x) for x in el] == [str(pkg)], el)
    calls = []
    real = subprocess.Popen
    subprocess.Popen = lambda cmd, **kw: calls.append(cmd)
    try:
        class A:
            action, package = 'repair', str(pkg)
        bo3map.restore_tools_shader = lambda *a, **k: None
        rc = bo3map.package_action(A())
    finally:
        subprocess.Popen = real
    cmd = calls[0] if calls else ''
    check('Repair opens one window', rc == 0 and len(calls) == 1, (rc, calls))
    check('... that runs refresh-installer, then the package\'s install.bat', 'refresh-installer' in cmd and cmd.index('refresh-installer') < cmd.index('install.bat')
          and ' && ' in cmd, cmd)
    src = (mk / 'mapkit_core' / 'bo3map.py').read_text(encoding='utf8')
    check('Repair is not the uninstall branch', "elif action == 'repair':" in src)
t = card_text()
if t:
    check('the card has the Repair button on installed maps', 'btn("Repair", "btn sm", () => pkgAction("repair", e)' in t and 'action === "repair"' in t)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
