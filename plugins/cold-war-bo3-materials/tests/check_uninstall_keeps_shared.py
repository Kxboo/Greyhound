"""2026-12-04 regression: uninstalling one package must KEEP files another installed package also ships (mp_mansion's uninstall deleted
the shared shader library lib\\silver_cw_* that zm_miami still needed: "One or more shaders failed to compile").
Two fake packages in a temp folder, both installed into a fake Black Ops III folder; uninstall A; the shared file stays, A's own goes."""
import shutil, sys, tempfile, types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import uninstall as U

tmp = Path(tempfile.mkdtemp(prefix='uninstall_shared_'))
try:
    bo3 = tmp / 'bo3game'
    (bo3).mkdir()
    (bo3 / 'BlackOps3.exe').write_bytes(b'fake')
    shared = Path('share/raw/shaders_stable/lib/silver_cw_lib_globals.hlsl')
    own_a = Path('share/raw/fx/cold_war/a/only_a.efx')
    own_b = Path('share/raw/fx/cold_war/b/only_b.efx')
    pk = {}
    for name, own in (('a', own_a), ('b', own_b)):
        p = tmp / 'exports' / name / ('%s_bo3_package' % name)
        for rel, text in ((shared, 'shared library'), (own, 'own ' + name)):
            (p / 'bo3' / rel).parent.mkdir(parents=True, exist_ok=True)
            (p / 'bo3' / rel).write_text(text)
            (bo3 / rel).parent.mkdir(parents=True, exist_ok=True)
            (bo3 / rel).write_text(text)
        (p / 'installer').mkdir(parents=True)
        (p / 'installer' / 'installed_into.txt').write_text(str(bo3))
        pk[name] = p
    reg = tmp / 'installed_packages.txt'
    reg.write_text('%s\n%s\n' % (pk['a'], pk['b']))
    U.REGISTRY = reg
    U.running = lambda: []          # a fake game folder: Radiant / a link running on this PC does not matter here
    said = []
    o = types.SimpleNamespace(packages=[str(pk['a'])], bo3=str(bo3), backup=str(tmp / 'backup'), keep_maps=False, keep_cache=True,
                              no_database=True, apply=True, ask=False, allow_undefined=False)
    code = U.run(o, say=said.append)
    ok_shared = (bo3 / shared).is_file()
    ok_own_gone = not (bo3 / own_a).exists()
    ok_b = (bo3 / own_b).is_file()
    ok_said = any('KEPT 1 files' in s for s in said)
    for name, ok in (('shared file kept', ok_shared), ("A's own file deleted", ok_own_gone), ("B's own file untouched", ok_b), ('the keep is said out loud', ok_said)):
        print('%s %s' % ('ok  ' if ok else 'FAIL', name))
    if not (ok_shared and ok_own_gone and ok_b and ok_said and code in (0, None)):
        print('\n'.join(said))
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
