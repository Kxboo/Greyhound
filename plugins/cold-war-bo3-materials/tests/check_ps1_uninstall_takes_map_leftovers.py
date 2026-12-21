"""2026-12-05 regression, the package's own uninstall.bat (install.ps1 -Uninstall): the map it made goes out together with what Black Ops III's
tools made for it (compiled map in share\\raw\\maps\\<kind>, players\\mods\\<map>, Radiant's timed autosaves), matched by the EXACT map name;
another map's files (zm_nuke_b next to zm_nuke) stay. A fake package and a fake Black Ops III folder; runs the real PowerShell."""
import os as _os_la, tempfile as _tf_la          # (2026-12-10) the installer remembers the Black Ops III folder under LOCALAPPDATA: a test never writes the user's own
_os_la.environ['LOCALAPPDATA'] = _tf_la.mkdtemp(prefix='cw_test_localappdata_')
import json, shutil, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import package

tmp = Path(tempfile.mkdtemp(prefix='ps1_uninstall_leftovers_'))
try:
    bo3 = tmp / 'bo3game'
    bo3.mkdir()
    (bo3 / 'BlackOps3.exe').write_bytes(b'fake')
    pkg = tmp / 'zm_nuke_bo3_package'
    inst = pkg / 'installer'
    (pkg / 'bo3' / 'source_data').mkdir(parents=True)
    inst.mkdir(parents=True)
    ps1 = package.INSTALL_PS1
    busy = next(ln for ln in ps1.splitlines() if ln.startswith('$busy = Get-Process'))
    ps1 = ps1.replace(busy, '$busy = $null          # the test: a fake game folder, the game or Radiant running on this PC does not matter')
    (inst / 'install.ps1').write_text(ps1, encoding='utf8')
    (inst / 'map.json').write_text(json.dumps(dict(maps=[dict(name='zm_nuke', kind='zm')])), encoding='utf8')
    (bo3 / 'source_data').mkdir()
    (bo3 / 'source_data' / 'zm_nuke.gdt').write_text('gdt')
    (inst / 'installed_files.txt').write_text('source_data\\zm_nuke.gdt\n', encoding='utf8')
    (inst / 'installed_into.txt').write_text(str(bo3), encoding='utf8')
    (inst / 'created_maps.txt').write_text('usermaps\\zm_nuke\nmap_source\\zm\\zm_nuke.map\n', encoding='utf8')
    (bo3 / 'usermaps' / 'zm_nuke' / 'zone').mkdir(parents=True)
    (bo3 / 'map_source' / 'zm').mkdir(parents=True)
    (bo3 / 'map_source' / 'zm' / 'zm_nuke.map').write_text('map')
    built = bo3 / 'share' / 'raw' / 'maps' / 'zm'
    built.mkdir(parents=True)
    ours = ['zm_nuke.d3dbsp', 'zm_nuke.d3dprt', 'zm_nuke.led', 'zm_nuke_metadata.json', 'zm_nuke_navmesh.hkt', 'zm_nuke_navvolume.hkt']
    theirs = ['zm_nuke_b.d3dbsp', 'zm_nuke_b_metadata.json', 'zm_nukem.d3dbsp']
    for n in ours + theirs:
        (built / n).write_text(n)
    for m in ('zm_nuke', 'zm_nuke_b'):
        (bo3 / 'players' / 'mods' / m).mkdir(parents=True)
        (bo3 / 'players' / 'mods' / m / 'config.cfg').write_text(m)
    ab = bo3 / 'radiant' / 'autosave_backup'
    ab.mkdir(parents=True)
    saves_ours = ['zm_nuke_2026_12_04_20_11_05.map']
    saves_theirs = ['zm_nuke_b_2026_12_05_02_11_05.map', 'zm_nuke_notes.map']
    for n in saves_ours + saves_theirs:
        (ab / n).write_text(n)
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(inst / 'install.ps1'), '-Uninstall', '-Bo3', str(bo3),
                        '-Yes', '-NoDatabase'], capture_output=True, text=True, timeout=120)
    away = sorted(inst.glob('removed_*')) + sorted(pkg.glob('removed_*'))
    aw = away[0] if away else tmp / 'none'
    checks = [
        ('exit 0', r.returncode == 0),
        ('map and usermaps moved out', not (bo3 / 'map_source' / 'zm' / 'zm_nuke.map').exists() and not (bo3 / 'usermaps' / 'zm_nuke').exists()),
        ('compiled zm_nuke files moved into removed_', all(not (built / n).exists() and (aw / 'share' / 'raw' / 'maps' / 'zm' / n).is_file() for n in ours)),
        ("zm_nuke_b's / zm_nukem's compiled files untouched", all((built / n).is_file() for n in theirs)),
        ('players/mods/zm_nuke moved, zm_nuke_b stays', not (bo3 / 'players' / 'mods' / 'zm_nuke').exists() and (bo3 / 'players' / 'mods' / 'zm_nuke_b').is_dir()),
        ("zm_nuke's autosave moved, the others stay", not (ab / saves_ours[0]).exists() and all((ab / n).is_file() for n in saves_theirs)),
    ]
    for name, ok in checks:
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
    if not all(ok for _, ok in checks):
        print(r.stdout[-3000:], r.stderr[-2000:])
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
