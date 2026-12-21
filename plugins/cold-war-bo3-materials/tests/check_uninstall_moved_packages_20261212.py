r"""(2026-12-12) An uninstall must find the package of every other Cold War map still installed, even when that package was MOVED.

zm_sat's uninstall dry run said "other packages installed here: 0": zm_nuke_c's package had been moved to D:, the installer's list
(installed_packages.txt) still named the old C: folder, so nothing checked what zm_nuke_c borrowed from zm_sat (50 definitions would have
been defined nowhere). Now: an installed Cold War map whose package is not found STOPS --apply (exit 4, nothing changed) and is named;
--other-package <folder> brings a moved package in (its borrowed definitions are put back into its installed GDT); --allow-missing-packages
removes anyway. A fake Black Ops III folder: zm_a (being removed) defines material mtl_shared; zm_b (installed, package moved) uses it and
its installed GDT left it out.
    <Greyhound>\tools\runtime\python.exe -I tests\check_uninstall_moved_packages_20261212.py
"""
import shutil
import sys
import tempfile
import types
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import uninstall as U          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def gdt(*entries):
    return '{\n' + ''.join('\t"%s" ( "%s.gdf" )\n\t{\n\t\t"colorMap" "%s"\n\t}\n' % (n, k, v) for k, n, v in entries) + '}\n'


def setup(t):
    bo3, a_pkg, b_pkg = t / 'bo3', t / 'c_drive' / 'zm_a_bo3_package', t / 'other_drive' / 'zm_b_bo3_package'
    files = {
        (bo3, 'source_data/cold_war/zm_a/zm_a_models.gdt'): gdt(('material', 'mtl_shared', 'pic_a'), ('material', 'mtl_a_own', 'pic_a')),
        (a_pkg / 'bo3', 'source_data/cold_war/zm_a/zm_a_models.gdt'): gdt(('material', 'mtl_shared', 'pic_a'), ('material', 'mtl_a_own', 'pic_a')),
        (bo3, 'map_source/_prefabs/cold_war/zm_a/zm_a.map'): 'a', (a_pkg / 'bo3', 'map_source/_prefabs/cold_war/zm_a/zm_a.map'): 'a',
        # zm_b: installed while zm_a was there, so its installed GDT LEFT OUT mtl_shared; its package (moved) has it
        (bo3, 'source_data/cold_war/zm_b/zm_b_models.gdt'): gdt(('material', 'mtl_b_own', 'pic_b')),
        (b_pkg / 'bo3', 'source_data/cold_war/zm_b/zm_b_models.gdt'): gdt(('material', 'mtl_b_own', 'pic_b'), ('material', 'mtl_shared', 'pic_a')),
        (b_pkg, 'installer/already_defined.txt'): 'material mtl_shared\n',
        (b_pkg, 'installer/installed_into.txt'): 'X:\\elsewhere\\Black Ops III\n',          # no longer the folder: found only through --other-package
    }
    for (root, rel), text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf8')
    (bo3 / 'gdtdb').mkdir(parents=True, exist_ok=True)
    (bo3 / 'BlackOps3.exe').write_bytes(b'')
    return bo3, a_pkg, b_pkg


U.running = lambda: []
U.REGISTRY = Path(tempfile.gettempdir()) / 'cw_uninst_moved_no_registry.txt'          # no installer list: the moved package is not in it
tmp = Path(tempfile.mkdtemp(prefix='cw_uninst_moved_'))
try:
    for case in ('refuse', 'other_package', 'allow_missing'):
        t = tmp / case
        bo3, a_pkg, b_pkg = setup(t)
        o = types.SimpleNamespace(packages=[str(a_pkg)], bo3=str(bo3), backup=str(t / 'backup'), keep_maps=True, keep_cache=True, no_database=True,
                                  apply=True, ask=False, allow_undefined=False, other_package=[str(b_pkg)] if case == 'other_package' else [],
                                  allow_missing_packages=case == 'allow_missing')
        said = []
        try:
            code = U.run(o, say=said.append)
        except SystemExit as e:
            code = e.code
        a_gone = not (bo3 / 'source_data/cold_war/zm_a/zm_a_models.gdt').is_file()
        b_text = (bo3 / 'source_data/cold_war/zm_b/zm_b_models.gdt').read_text(encoding='utf8')
        if case == 'refuse':
            check('a map whose package is not found STOPS the uninstall (exit 4)', code == 4, (code, said[-4:]))
            check('   nothing was removed', not a_gone)
            check('   the map is named', any('zm_b' in s and 'NOT found' in s for s in said), said[:6])
        elif case == 'other_package':
            check('--other-package: the uninstall runs', a_gone and code in (0, None), (code, said[-6:]))
            check('   the moved package is counted', any('other packages installed here: 1' in s for s in said), [s for s in said if 'other packages' in s])
            check('   what zm_b borrowed is put back into its installed GDT', '"mtl_shared"' in b_text, b_text)
        else:
            check('--allow-missing-packages: removes anyway', a_gone, (code, said[-4:]))
            check('   (and nothing is put back: the package was not checked)', '"mtl_shared"' not in b_text)
    check('package_maps reads a package\'s map folders', U.package_maps(setup(tmp / 'pm')[2]) == {'zm_b'})
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
