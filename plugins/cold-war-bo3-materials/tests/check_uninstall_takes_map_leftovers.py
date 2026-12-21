"""2026-12-05 regression: uninstalling zm_nuke and zm_nuke_b left behind what Black Ops III's own tools made for the maps (the compiled map in
share\\raw\\maps\\zm: .d3dbsp / .d3dprt / .led / _metadata.json / _navmesh.hkt / _navvolume.hkt, 1.7 GB), players\\mods\\<map> and Radiant's
timed autosaves. Now the uninstall moves them to its backup, matched by the EXACT map name: uninstalling zm_nuke must not touch zm_nuke_b."""
import shutil, sys, tempfile, types, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import uninstall as U

tmp = Path(tempfile.mkdtemp(prefix='uninstall_leftovers_'))
try:
    bo3 = tmp / 'bo3game'
    bo3.mkdir()
    (bo3 / 'BlackOps3.exe').write_bytes(b'fake')
    pkg = tmp / 'exports' / 'zm_nuke_bo3_package'
    (pkg / 'bo3' / 'source_data').mkdir(parents=True)
    (pkg / 'installer').mkdir(parents=True)
    (pkg / 'installer' / 'installed_into.txt').write_text(str(bo3))
    (pkg / 'installer' / 'map.json').write_text(json.dumps(dict(maps=[dict(name='zm_nuke', kind='zm')])))
    built = bo3 / 'share' / 'raw' / 'maps' / 'zm'
    built.mkdir(parents=True)
    ours = ['zm_nuke.d3dbsp', 'zm_nuke.d3dprt', 'zm_nuke.led', 'zm_nuke_metadata.json', 'zm_nuke_navmesh.hkt', 'zm_nuke_navvolume.hkt']
    theirs = ['zm_nuke_b.d3dbsp', 'zm_nuke_b.led', 'zm_nuke_b_metadata.json', 'zm_nuke_b_navmesh.hkt', 'zm_nukem.d3dbsp']
    for n in ours + theirs:
        (built / n).write_text(n)
    for m in ('zm_nuke', 'zm_nuke_b'):
        (bo3 / 'players' / 'mods' / m).mkdir(parents=True)
        (bo3 / 'players' / 'mods' / m / 'config.cfg').write_text(m)
    ab = bo3 / 'radiant' / 'autosave_backup'
    ab.mkdir(parents=True)
    saves_ours = ['zm_nuke_2026_12_04_20_11_05.map', 'ZM_NUKE_2026_12_05_01_02_03.map']
    saves_theirs = ['zm_nuke_b_2026_12_05_02_11_05.map', 'zm_nuke_notes.map']
    for n in saves_ours + saves_theirs:
        (ab / n).write_text(n)
    reg = tmp / 'installed_packages.txt'
    reg.write_text('%s\n' % pkg)
    U.REGISTRY = reg
    U.running = lambda: []
    said = []
    o = types.SimpleNamespace(packages=[str(pkg)], bo3=str(bo3), backup=str(tmp / 'backup'), keep_maps=False, keep_cache=True,
                              no_database=True, apply=True, ask=False, allow_undefined=False)
    code = U.run(o, say=said.append)
    bk = tmp / 'backup' / 'maps'
    checks = [
        ('compiled zm_nuke files moved', all(not (built / n).exists() and (bk / 'share' / 'raw' / 'maps' / 'zm' / n).is_file() for n in ours)),
        ("zm_nuke_b's / zm_nukem's compiled files untouched", all((built / n).is_file() for n in theirs)),
        ('players/mods/zm_nuke moved', not (bo3 / 'players' / 'mods' / 'zm_nuke').exists() and (bk / 'players' / 'mods' / 'zm_nuke' / 'config.cfg').is_file()),
        ('players/mods/zm_nuke_b untouched', (bo3 / 'players' / 'mods' / 'zm_nuke_b' / 'config.cfg').is_file()),
        ("zm_nuke's autosaves moved", all(not (ab / n).exists() for n in saves_ours)),
        ("zm_nuke_b's autosave and other maps untouched", all((ab / n).is_file() for n in saves_theirs)),
        ('said out loud', any('the compiled map (6 files' in s and '2 Radiant autosaves' in s and 'players/mods/zm_nuke' in s for s in said)),
    ]
    for name, ok in checks:
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
    if not all(ok for _, ok in checks) or code not in (0, None):
        print('exit', code)
        print('\n'.join(said))
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
